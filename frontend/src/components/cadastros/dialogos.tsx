import { useId, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import {
  lerBancarios,
  mudarStatus,
  registrarAviso,
  type Bancarios,
  type ParDetalhado,
  type StatusPar,
} from '../../pages/cadastros/api';
import { IconAlert, IconShield } from '../Icons';
import { ModalDialog } from '../ModalDialog';
import { STATUS_LABEL, TRANSICOES, exigeObservacao } from './status';

/** Mensagem para o usuário; nunca repete valores enviados (o 422 só traz o campo). */
export function mensagemErro(
  error: unknown,
  acao: string,
  rotulos: Record<string, string> = {},
): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return `Seu papel não tem permissão para ${acao}.`;
    if (error.status === 404) return 'Registro não encontrado. Ele pode ter sido removido.';
    if (error.status === 409)
      return 'O status mudou enquanto você decidia. Recarregamos o pedido; escolha de novo.';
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

export function MudarStatusDialog({
  par,
  seguradoraNome,
  onClose,
  onRecarregar,
  onUnauthorized,
}: ParDialogProps) {
  const opcoes = TRANSICOES[par.status];
  const [para, setPara] = useState<StatusPar | ''>('');
  const [observacao, setObservacao] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [erroCampo, setErroCampo] = useState<'para' | 'observacao' | null>(null);
  const [enviando, setEnviando] = useState(false);
  const obsId = useId();
  const erroId = useId();
  const obsObrigatoria = exigeObservacao(par.status);
  const formId = useId();
  const opcoesRef = useRef<HTMLFieldSetElement | null>(null);
  const obsRef = useRef<HTMLTextAreaElement | null>(null);

  const marcarErro = (campo: 'para' | 'observacao' | null, mensagem: string) => {
    setErro(mensagem);
    setErroCampo(campo);
    if (campo === 'para') opcoesRef.current?.querySelector('input')?.focus();
    if (campo === 'observacao') obsRef.current?.focus();
  };

  // Depois de um 409 o pedido é recarregado e o status de origem pode mudar.
  const escolhido = para && opcoes.includes(para) ? para : '';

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
    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      await mudarStatus(par.id, escolhido, observacao.trim() || null);
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      marcarErro(
        campoInvalido(error, ['para', 'observacao'] as const),
        mensagemErro(error, 'mudar o status', { para: 'Novo status', observacao: 'Observação' }),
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
  ['conta', 'Conta'],
  ['digito', 'Dígito'],
  ['pix_tipo', 'Tipo de chave PIX'],
  ['pix_chave', 'Chave PIX'],
];

export function BancariosDialog({
  pedidoId,
  onClose,
  onUnauthorized,
}: {
  pedidoId: string;
  onClose: () => void;
  onUnauthorized: () => void;
}) {
  // Os dados ficam só neste estado: somem quando o diálogo fecha.
  const [dados, setDados] = useState<Bancarios | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [lendo, setLendo] = useState(false);

  const ler = async () => {
    setLendo(true);
    setErro(null);
    try {
      setDados(await lerBancarios(pedidoId));
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErro(mensagemErro(error, 'ler os dados bancários'));
    } finally {
      setLendo(false);
    }
  };

  return (
    <ModalDialog
      open
      title="Dados bancários"
      onClose={onClose}
      footer={
        dados ? (
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Fechar
          </button>
        ) : (
          <>
            <button type="button" className="btn btn-secondary" onClick={onClose} disabled={lendo}>
              Cancelar
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={ler}
              disabled={lendo}
              aria-busy={lendo}
            >
              {lendo ? 'Lendo…' : 'Ver dados e registrar leitura'}
            </button>
          </>
        )
      }
    >
      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erro}</span>
        </div>
      ) : null}
      {dados ? (
        <dl className="detail-grid">
          {ROTULOS_BANCARIOS.map(([chave, rotulo]) => (
            <div key={chave} className="detail-field">
              <dt>{rotulo}</dt>
              <dd className="mono">{dados[chave] ?? '—'}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <div className="alert alert-warn" role="note">
          {IconShield}
          <span>
            Esta leitura fica registrada na auditoria com seu nome, a data e o pedido. Abra só
            quando precisar dos dados para o cadastro.
          </span>
        </div>
      )}
    </ModalDialog>
  );
}
