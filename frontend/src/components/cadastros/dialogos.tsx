import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import {
  MENSAGEM_LEITURA_OCUPADA,
  lerBancarios,
  mudarStatus,
  registrarAviso,
  type Bancarios,
  type ParDetalhado,
  type StatusPar,
} from '../../pages/cadastros/api';
import { IconAlert } from '../Icons';
import { ModalDialog } from '../ModalDialog';
import { STATUS_LABEL, exigeObservacao, transicoes } from './status';

/** Mensagem para o usuário; nunca repete valores enviados (o 422 só traz o campo). */
export function mensagemErro(
  error: unknown,
  acao: string,
  rotulos: Record<string, string> = {},
): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return `Seu papel não tem permissão para ${acao}.`;
    if (error.status === 404) return 'Registro não encontrado. Ele pode ter sido removido.';
    if (error.status === 409) {
      if (error.detail === 'sem_aceite') {
        return 'Bloqueado: este pedido ainda aguarda o aceite da corretora para esta seguradora.';
      }
      if (error.detail === 'enviado_por_fora') {
        return 'Este par foi enviado por fora do CRM e não entra na fila de preparo.';
      }
      if (error.detail === 'divergencia_bloqueia') {
        return 'Bloqueado: há divergência de CNPJ ou situação na Receita que impede o preparo.';
      }
      if (error.detail === 'documento_removido') {
        return 'Um documento foi removido enquanto você liberava. Recarregamos o pedido; confira os documentos e libere de novo.';
      }
      return 'O status mudou enquanto você decidia. Recarregamos o pedido; escolha de novo.';
    }
    if (error.status === 503 && error.detail === 'ocupado') {
      return MENSAGEM_LEITURA_OCUPADA;
    }
    if (error.status === 422) {
      const rotulo = error.campo ? rotulos[error.campo] : undefined;
      return rotulo
        ? `O campo “${rotulo}” está inválido. Revise e tente de novo.`
        : 'Algum campo está inválido. Revise e tente de novo.';
    }
  }
  return `Não foi possível ${acao}. Verifique a conexão e tente de novo.`;
}

/** Campo apontado por um 422, se for um dos campos do formulário. */
export function campoInvalido<T extends string>(error: unknown, campos: readonly T[]): T | null {
  return error instanceof ApiError &&
    error.status === 422 &&
    (campos as readonly string[]).includes(error.campo ?? '')
    ? (error.campo as T)
    : null;
}

interface ParDialogProps {
  par: ParDetalhado;
  seguradoraNome: string;
  onClose: () => void;
  /** Recarrega o pedido (depois de salvar ou de um 409). */
  onRecarregar: () => void;
  onUnauthorized: () => void;
}

type AlterarStatus = components['schemas']['AlterarStatus'];
type MotivoRecusa = NonNullable<AlterarStatus['motivo_recusa']>;

export const MOTIVOS_RECUSA = {
  documentacao_incompleta: 'Documentação incompleta',
  restricao_cadastral: 'Restrição cadastral/financeira',
  susep_irregular: 'SUSEP irregular',
  fora_do_perfil: 'Fora do perfil da seguradora',
  ja_cadastrada: 'Corretora já cadastrada',
  outro: 'Outro',
} satisfies Record<MotivoRecusa, string>;

const CAMPOS_STATUS = {
  para: 'Novo status',
  observacao: 'Observação',
  motivo_recusa: 'Motivo da recusa',
  motivo_recusa_texto: 'Detalhe do motivo',
};
type CampoStatus = keyof typeof CAMPOS_STATUS;
const CAMPOS_STATUS_VALIDOS = Object.keys(CAMPOS_STATUS) as CampoStatus[];

export function MudarStatusDialog({
  par,
  seguradoraNome,
  onClose,
  onRecarregar,
  onUnauthorized,
}: ParDialogProps) {
  const opcoes = transicoes(par);
  const [para, setPara] = useState<StatusPar | ''>('');
  const [motivo, setMotivo] = useState<MotivoRecusa | ''>('');
  const [motivoTexto, setMotivoTexto] = useState('');
  const [observacao, setObservacao] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [erroCampo, setErroCampo] = useState<CampoStatus | null>(null);
  const [enviando, setEnviando] = useState(false);
  const obsId = useId();
  const motivoId = useId();
  const motivoTextoId = useId();
  const erroId = useId();
  const formId = useId();
  const opcoesRef = useRef<HTMLFieldSetElement | null>(null);
  const obsRef = useRef<HTMLTextAreaElement | null>(null);

  const motivoRef = useRef<HTMLSelectElement | null>(null);
  const motivoTextoRef = useRef<HTMLInputElement | null>(null);

  const marcarErro = (campo: CampoStatus | null, mensagem: string) => {
    setErro(mensagem);
    setErroCampo(campo);
    if (campo === 'para') opcoesRef.current?.querySelector('input')?.focus();
    if (campo === 'observacao') obsRef.current?.focus();
    if (campo === 'motivo_recusa') motivoRef.current?.focus();
    if (campo === 'motivo_recusa_texto') motivoTextoRef.current?.focus();
  };

  // Depois de um 409 o pedido é recarregado e o status de origem pode mudar.
  const escolhido = para && opcoes.includes(para) ? para : '';

  const recusado = escolhido === 'recusado';
  const obsObrigatoria = exigeObservacao(par.status, escolhido);

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!escolhido) {
      marcarErro('para', 'Escolha o novo status.');
      return;
    }
    if (obsObrigatoria && !observacao.trim()) {
      marcarErro('observacao', 'Descreva o que foi visto na seguradora antes de confirmar.');
      return;
    }
    if (recusado && !motivo) {
      marcarErro('motivo_recusa', 'Escolha o motivo da recusa.');
      return;
    }
    const detalhe = motivoTexto.trim();
    if (recusado && motivo === 'outro' && !detalhe) {
      marcarErro('motivo_recusa_texto', 'Descreva o motivo da recusa.');
      return;
    }
    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      if (recusado && motivo) {
        const body: AlterarStatus = {
          para: escolhido,
          observacao: observacao.trim() || null,
          motivo_recusa: motivo,
          ...(motivo === 'outro' ? { motivo_recusa_texto: detalhe } : {}),
        };
        await apiFetch(`/cadastros/pares/${encodeURIComponent(par.id)}/status`, {
          method: 'POST',
          body,
        });
      } else {
        await mudarStatus(par.id, escolhido, observacao.trim() || null);
      }
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      marcarErro(
        campoInvalido(error, CAMPOS_STATUS_VALIDOS),
        mensagemErro(error, 'mudar o status', CAMPOS_STATUS),
      );
      if (error instanceof ApiError && error.status === 409) onRecarregar();
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      title={`Mudar status — ${seguradoraNome}`}
      description={`Status atual: ${STATUS_LABEL[par.status]}.`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={enviando || opcoes.length === 0}
            aria-busy={enviando}
          >
            {enviando ? 'Salvando…' : 'Confirmar'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert" id={erroId}>
            {IconAlert}
            <span>{erro}</span>
          </div>
        ) : null}

        {opcoes.length === 0 ? (
          <p className="surface-card-desc">Este status é final. Para reabrir, crie um pedido novo.</p>
        ) : (
          <fieldset
            className="cad-opcoes"
            ref={opcoesRef}
            aria-describedby={erroCampo === 'para' ? erroId : undefined}
          >
            <legend className="field-label" style={{ marginBottom: 6 }}>
              Novo status
            </legend>
            {opcoes.map((op) => (
              <label key={op} className="cad-opcao">
                <input
                  type="radio"
                  name="para"
                  value={op}
                  checked={escolhido === op}
                  aria-invalid={erroCampo === 'para'}
                  onChange={() => setPara(op)}
                />
                <span>{STATUS_LABEL[op]}</span>
              </label>
            ))}
          </fieldset>
        )}

        {recusado && (
          <div className="field">
            <label htmlFor={motivoId} className="field-label">
              {CAMPOS_STATUS.motivo_recusa}
            </label>
            <select
              id={motivoId}
              ref={motivoRef}
              className="select"
              required
              value={motivo}
              aria-invalid={erroCampo === 'motivo_recusa'}
              aria-describedby={erroCampo === 'motivo_recusa' ? erroId : undefined}
              onChange={(e) => setMotivo(e.target.value as MotivoRecusa | '')}
            >
              <option value="">Selecione um motivo</option>
              {Object.entries(MOTIVOS_RECUSA).map(([codigo, rotulo]) => (
                <option key={codigo} value={codigo}>
                  {rotulo}
                </option>
              ))}
            </select>
          </div>
        )}

        {recusado && motivo === 'outro' && (
          <div className="field">
            <label htmlFor={motivoTextoId} className="field-label">
              {CAMPOS_STATUS.motivo_recusa_texto}
            </label>
            <input
              id={motivoTextoId}
              ref={motivoTextoRef}
              className="input"
              type="text"
              required
              maxLength={200}
              value={motivoTexto}
              aria-invalid={erroCampo === 'motivo_recusa_texto'}
              aria-describedby={erroCampo === 'motivo_recusa_texto' ? erroId : undefined}
              onChange={(e) => setMotivoTexto(e.target.value)}
            />
          </div>
        )}

        <div className="field">
          <label htmlFor={obsId} className="field-label">
            Observação{obsObrigatoria ? ' (obrigatória)' : ' (opcional)'}
          </label>
          <textarea
            id={obsId}
            ref={obsRef}
            className="textarea"
            rows={3}
            maxLength={2000}
            required={obsObrigatoria}
            aria-required={obsObrigatoria}
            aria-invalid={erroCampo === 'observacao'}
            aria-describedby={erroCampo === 'observacao' ? erroId : undefined}
            placeholder={
              obsObrigatoria ? 'O que aparece no portal da seguradora para este CNPJ…' : undefined
            }
            value={observacao}
            onChange={(e) => setObservacao(e.target.value)}
          />
        </div>
      </form>
    </ModalDialog>
  );
}

function agoraLocal(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

export function AvisoDialog({
  par,
  seguradoraNome,
  onClose,
  onRecarregar,
  onUnauthorized,
}: ParDialogProps) {
  const [em, setEm] = useState(agoraLocal);
  const [observacao, setObservacao] = useState(par.corretor_avisado_obs ?? '');
  const [erro, setErro] = useState<string | null>(null);
  const [erroCampo, setErroCampo] = useState<'em' | 'observacao' | null>(null);
  const [enviando, setEnviando] = useState(false);
  const emId = useId();
  const obsId = useId();
  const formId = useId();
  const erroId = useId();
  const emRef = useRef<HTMLInputElement | null>(null);
  const obsRef = useRef<HTMLTextAreaElement | null>(null);

  const marcarErro = (campo: 'em' | 'observacao' | null, mensagem: string) => {
    setErro(mensagem);
    setErroCampo(campo);
    (campo === 'em' ? emRef : campo === 'observacao' ? obsRef : null)?.current?.focus();
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new Date(em);
    if (!em || Number.isNaN(data.getTime())) {
      marcarErro('em', 'Informe quando o corretor foi avisado.');
      return;
    }
    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      await registrarAviso(par.id, data.toISOString(), observacao.trim() || null);
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      marcarErro(
        campoInvalido(error, ['em', 'observacao'] as const),
        mensagemErro(error, 'registrar o aviso', { em: 'Avisado em', observacao: 'Observação' }),
      );
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      title={`Corretor avisado — ${seguradoraNome}`}
      description="Registre quando o corretor foi informado do andamento deste cadastro."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={enviando}
            aria-busy={enviando}
          >
            {enviando ? 'Salvando…' : 'Registrar aviso'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert" id={erroId}>
            {IconAlert}
            <span>{erro}</span>
          </div>
        ) : null}
        <div className="field">
          <label htmlFor={emId} className="field-label">
            Avisado em
          </label>
          <input
            id={emId}
            ref={emRef}
            type="datetime-local"
            className="input"
            value={em}
            max={agoraLocal()}
            required
            aria-invalid={erroCampo === 'em'}
            aria-describedby={erroCampo === 'em' ? erroId : undefined}
            onChange={(e) => setEm(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={obsId} className="field-label">
            Observação (opcional)
          </label>
          <textarea
            id={obsId}
            ref={obsRef}
            className="textarea"
            rows={3}
            maxLength={2000}
            aria-invalid={erroCampo === 'observacao'}
            aria-describedby={erroCampo === 'observacao' ? erroId : undefined}
            placeholder="Canal usado e o que foi combinado…"
            value={observacao}
            onChange={(e) => setObservacao(e.target.value)}
          />
        </div>
      </form>
    </ModalDialog>
  );
}

const ROTULOS_BANCARIOS: [keyof Bancarios, string][] = [
  ['banco_codigo', 'Banco'],
  ['agencia', 'Agência'],
  ['agencia_digito', 'Dígito da agência'],
  ['conta', 'Conta'],
  ['digito', 'Dígito'],
  ['pix_tipo', 'Tipo de chave PIX'],
  ['pix_chave', 'Chave PIX'],
];

export function ListaDadosBancarios({ dados }: { dados: Bancarios }) {
  return (
    <dl className="detail-grid" aria-label="Dados bancários atuais">
      {ROTULOS_BANCARIOS.map(([chave, rotulo]) => (
        <div key={chave} className="detail-field">
          <dt>{rotulo}</dt>
          <dd className="mono">{dados[chave] ?? '—'}</dd>
        </div>
      ))}
    </dl>
  );
}

export function BancariosCard({
  pedidoId,
  onUnauthorized,
}: {
  pedidoId: string;
  onUnauthorized: () => void;
}) {
  const [dados, setDados] = useState<Bancarios | null>();
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    lerBancarios(pedidoId, controller.signal)
      .then((bancarios) => {
        if (!controller.signal.aborted) setDados(bancarios);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
        } else if (error instanceof ApiError && error.status === 404) {
          setDados(null);
        } else {
          setErro(mensagemErro(error, 'ler os dados bancários'));
        }
      });
    return () => controller.abort();
  }, [pedidoId, onUnauthorized]);

  return (
    <section className="surface-card" aria-labelledby="sec-bancarios">
      <h2 id="sec-bancarios" className="surface-card-title">Dados bancários</h2>
      {erro ? (
        <p className="surface-card-desc">{erro}</p>
      ) : dados === undefined ? (
        <p className="surface-card-desc">Carregando dados bancários…</p>
      ) : dados ? (
        <ListaDadosBancarios dados={dados} />
      ) : (
        <p className="surface-card-desc">Sem dados bancários registrados.</p>
      )}
    </section>
  );
}

const RECUSA_DESCARTE: Record<string, string> = {
  marca_mudou:
    'A marca mudou enquanto você decidia. Nada foi descartado. Recarregamos o pedido; feche e confira a marca atual.',
  execucao_em_andamento:
    'Há um robô em execução neste par. Nada foi descartado; tente quando ele terminar.',
  sem_marca_ja_cadastrado: 'Este par não tem mais a marca “já cadastrado”. Recarregamos o pedido.',
};

/** #550: descarta só a marca que estava na tela quando o diálogo abriu. */
export function DescartarMarcaDialog({
  par,
  seguradoraNome,
  onClose,
  onRecarregar,
  onUnauthorized,
}: ParDialogProps) {
  const [marca] = useState(par.marca_ja_cadastrado ?? '');
  const [motivo, setMotivo] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [erroMotivo, setErroMotivo] = useState(false);
  // Recusado: repetir o envio não muda nada; só resta fechar e olhar a tela recarregada.
  const [recusado, setRecusado] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const motivoId = useId();
  const erroId = useId();
  const formId = useId();
  const motivoRef = useRef<HTMLTextAreaElement | null>(null);
  const fecharRef = useRef<HTMLButtonElement | null>(null);

  // O botão de envio sai da tela na recusa; sem isto o foco do teclado se perde.
  useEffect(() => {
    if (recusado && !enviando) fecharRef.current?.focus();
  }, [recusado, enviando]);

  const motivoInvalido = () => {
    setErro('Escreva o motivo com 5 a 300 caracteres.');
    setErroMotivo(true);
    motivoRef.current?.focus();
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const texto = motivo.trim();
    if (texto.length < 5 || texto.length > 300) {
      motivoInvalido();
      return;
    }
    setEnviando(true);
    setErro(null);
    setErroMotivo(false);
    try {
      await apiFetch(`/cadastros/pares/${encodeURIComponent(par.id)}/ja-cadastrado/descartar`, {
        method: 'POST',
        body: { motivo: texto, marca },
      });
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 422) {
        motivoInvalido();
        return;
      }
      const recusa =
        error instanceof ApiError && error.status === 409
          ? RECUSA_DESCARTE[String(error.detail)]
          : undefined;
      setErro(recusa ?? mensagemErro(error, 'descartar a marca'));
      if (error instanceof ApiError && [403, 404, 409].includes(error.status)) {
        setRecusado(true);
        onRecarregar();
      }
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      title={`Descartar marca “já cadastrado” — ${seguradoraNome}`}
      description="Use só depois de conferir na seguradora que a corretora não está cadastrada. Um resultado novo do robô ou da sondagem volta a marcar."
      onClose={onClose}
      footer={
        <>
          <button
            ref={fecharRef}
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            disabled={enviando}
          >
            {recusado ? 'Fechar' : 'Cancelar'}
          </button>
          {recusado ? null : (
            <button
              type="submit"
              form={formId}
              className="btn btn-primary"
              disabled={enviando}
              aria-busy={enviando}
            >
              {enviando ? 'Descartando…' : 'Descartar marca'}
            </button>
          )}
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert" id={erroId}>
            {IconAlert}
            <span>{erro}</span>
          </div>
        ) : null}
        <div className="field">
          <label htmlFor={motivoId} className="field-label">
            Motivo (5 a 300 caracteres)
          </label>
          <textarea
            id={motivoId}
            ref={motivoRef}
            className="textarea"
            rows={3}
            maxLength={300}
            required
            value={motivo}
            aria-invalid={erroMotivo}
            aria-describedby={erroMotivo ? erroId : undefined}
            onChange={(e) => setMotivo(e.target.value)}
          />
        </div>
      </form>
    </ModalDialog>
  );
}
