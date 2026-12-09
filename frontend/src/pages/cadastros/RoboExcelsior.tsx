import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { mensagemErro } from '../../components/cadastros/dialogos';
import { ModalDialog } from '../../components/ModalDialog';
import { formatarDataHora } from '../../utils/documentos';
import {
  confirmarEnvio,
  dispararRobo,
  lerCanario,
  lerFinalizacao,
  lerPrevia,
  reconciliarEnvio,
  type CampoPrevia,
  type Canario,
  type ExecucaoRobo,
  type Finalizacao,
  type RecusaEnvio,
  type RecusaRobo,
  type StatusPar,
} from './api';

// Specs 017i (F4a) e 017j (F4b): o robô preenche o site da Excelsior e para antes de
// "Finalizar"; só o gestor confirma o envio, preso ao hash da prévia que está vendo.
const SITUACAO: Record<ExecucaoRobo['situacao'], { label: string; cls: string }> = {
  pendente: { label: 'Na fila', cls: 'badge badge-warn' },
  rodando: { label: 'Preenchendo', cls: 'badge badge-warn' },
  previa_pronta: { label: 'Prévia pronta', cls: 'badge badge-success' },
  ja_cadastrado: { label: 'Já cadastrado — conferir', cls: 'badge badge-warn' },
  revisao_manual: { label: 'Revisão manual', cls: 'badge badge-warn' },
  bloqueado: { label: 'Bloqueado', cls: 'badge badge-error' },
  erro: { label: 'Falhou', cls: 'badge badge-error' },
  cancelada: { label: 'Cancelada', cls: 'badge badge-neutral' },
};

const SITUACAO_ENVIO: Record<Finalizacao['situacao'], { label: string; cls: string }> = {
  pendente: { label: 'Envio confirmado — na fila', cls: 'badge badge-warn' },
  rodando: { label: 'Enviando', cls: 'badge badge-warn' },
  enviado: { label: 'Enviado pelo robô', cls: 'badge badge-success' },
  envio_indeterminado: { label: 'Envio indeterminado', cls: 'badge badge-error' },
  abortada: { label: 'Envio interrompido sem clicar', cls: 'badge badge-warn' },
  cancelada: { label: 'Envio cancelado', cls: 'badge badge-neutral' },
  ja_cadastrado: { label: 'Já cadastrado — conferir', cls: 'badge badge-warn' },
  revisao_manual: { label: 'Revisão manual', cls: 'badge badge-warn' },
};

const MOTIVO: Record<string, string> = {
  ja_cadastrado: 'a Excelsior diz que o CNPJ já tem cadastro; o robô parou sem alterar nada',
  modo_atualizar: 'o site abriu em "Atualize seus dados"',
  modo_incerto: 'não deu para confirmar que é um cadastro novo',
  assessoria_nome_vazio: 'o nome da assessoria não apareceu no site',
  sem_aceite: 'o pedido não tem aceite com a Ciência da Excelsior',
  status_invalido: 'o par saiu de "Pronto para envio"',
  config_incompleta: 'configuração da Excelsior incompleta',
  tela: 'a tela do site não era a esperada',
  tentativas: 'o robô parou três vezes no meio',
  hash_divergente: 'os dados mudaram depois da prévia aprovada',
  previa_expirada: 'a prévia passou de 24 h',
  envio_real_desligado: 'o envio real foi desligado',
  envio_desligado: 'o envio real foi desligado',
  canario_falhou: 'o canário viu o site mudar',
  transicao_invalida: 'o par saiu de "Pronto para envio"',
  lease_vencida: 'o robô parou no meio',
  sem_protocolo: 'o site não mostrou o protocolo depois de "Finalizar"',
  erro_pos_clique: 'o robô falhou depois de clicar em "Finalizar"',
  status_mudou: 'o status do par mudou durante o envio',
  banco_nao_encontrado: 'o banco do pedido não existe na lista do site',
  seguradora_site: 'uma seguradora do pedido não existe na lista do site',
  simples_ausente: 'o pedido não diz se a corretora é do Simples Nacional',
  telefone_ausente: 'o pedido está sem telefone de contato',
  modo_cpf: 'o site pediu campos de pessoa física (PIS/INSS ou dependentes)',
  contato_tipo_ausente: 'falta o valor fixo "tipo do contato" na configuração da Excelsior',
  conheceu_ausente: 'falta o valor fixo "como conheceu" na configuração da Excelsior',
  conheceu_detalhe_ausente: 'falta o detalhe de "como conheceu" na configuração da Excelsior',
  rede_social_ausente: 'falta o valor fixo "sem rede social" na configuração da Excelsior',
  seguradoras_site_ausente: 'falta a lista de seguradoras do site na configuração da Excelsior',
  outras_seguradoras_ausente: 'falta o texto de "Outras seguradoras" na configuração da Excelsior',
  especialidades_ausente: 'falta a lista de especialidades na configuração da Excelsior',
  seguradora_sem_robo: 'esta seguradora ainda não tem robô',
  segunda_etapa_nao_abriu: 'o site não passou para a etapa 2 depois do CNPJ (a SUSEP pode ter recusado o documento)',
  segunda_etapa_incompleta: 'o site não liberou "Próximo" na etapa 2: algum campo obrigatório ficou vazio ou inválido',
};

// mostra o código cru junto do texto, para facilitar o suporte
const motivoTexto = (codigo: string) => (MOTIVO[codigo] ? `${MOTIVO[codigo]} (${codigo})` : codigo);

const RECUSA: Record<RecusaRobo, string> = {
  robo_indisponivel: 'Não há robô para esta seguradora.',
  status_invalido: 'O par precisa estar em "Pronto para envio".',
  sem_aceite: 'Bloqueado: o pedido não tem aceite com a Ciência da Excelsior.',
  ja_na_fila: 'O robô já está com este par na fila.',
};

const RECUSA_ENVIO: Record<RecusaEnvio, string> = {
  hash_divergente: 'Os dados mudaram depois da prévia. Dispare o preparo de novo.',
  previa_expirada: 'A prévia expirou (24 h). Dispare o preparo de novo.',
  envio_real_desligado: 'O envio real da Excelsior está desligado na configuração.',
  canario_falhou: 'O canário está falhando: siga pelo envio manual.',
  sem_aceite_seguradora: 'O pedido não tem aceite com a Ciência da Excelsior.',
  execucao_em_andamento: 'Já há um envio em andamento ou sem reconciliar neste par.',
  transicao_invalida: 'O par precisa estar em "Pronto para envio".',
};

const POLL_INICIAL_MS = 3000;
const POLL_MAXIMO_MS = 30000;

function valorTexto({ valor: v }: CampoPrevia) {
  if (typeof v === 'boolean') return v ? 'Sim' : 'Não';
  if (Array.isArray(v)) return v.length > 0 ? v.join(', ') : '—';
  return v === '' ? '—' : v;
}

export function RoboExcelsior({
  parId,
  status,
  onUnauthorized,
  onRecarregar,
}: {
  parId: string;
  status: StatusPar;
  onUnauthorized: () => void;
  onRecarregar?: () => void;
}) {
  const { user } = useAuth();
  const gestor = user?.papel === 'gestor';
  const [execucao, setExecucao] = useState<ExecucaoRobo | null | undefined>(undefined);
  const [envio, setEnvio] = useState<Finalizacao | null>(null);
  const [canario, setCanario] = useState<Canario | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [disparando, setDisparando] = useState(false);
  const [dialogo, setDialogo] = useState<'confirmar' | 'reconciliar' | null>(null);

  const carregar = useCallback(
    (signal?: AbortSignal) =>
      Promise.all([lerPrevia(parId, signal), lerFinalizacao(parId, signal), lerCanario(signal)])
        .then(([previa, final, saude]) => {
          setExecucao(previa);
          setEnvio(final);
          setCanario(saude);
        })
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === 'AbortError') return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized();
            return;
          }
          setErro('Não foi possível carregar a prévia do robô.');
        }),
    [parId, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void carregar(controller.signal);
    return () => controller.abort();
  }, [carregar]);

  async function disparar() {
    setDisparando(true);
    setErro(null);
    try {
      await dispararRobo(parId);
      await carregar();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const codigo = error instanceof ApiError ? (error.detail as RecusaRobo | undefined) : undefined;
      setErro(codigo && codigo in RECUSA ? RECUSA[codigo] : 'Não foi possível disparar o robô.');
    } finally {
      setDisparando(false);
    }
  }

  const ativo = execucao?.situacao === 'pendente' || execucao?.situacao === 'rodando';
  const enviando = envio?.situacao === 'pendente' || envio?.situacao === 'rodando';
  const emAndamento = ativo || enviando;

  // Enquanto o robô trabalha, relê a execução com backoff; para ao sair da tela ou num estado final.
  useEffect(() => {
    if (!emAndamento) return;
    const controller = new AbortController();
    let atraso = POLL_INICIAL_MS;
    let timer: ReturnType<typeof setTimeout>;
    const agendar = () => {
      timer = setTimeout(() => {
        void carregar(controller.signal).then(() => {
          if (controller.signal.aborted) return;
          atraso = Math.min(atraso * 2, POLL_MAXIMO_MS);
          agendar();
        });
      }, atraso);
    };
    agendar();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [emAndamento, carregar]);

  // Ao terminar, o robô pode ter mudado o status do par: recarrega o pedido.
  const estavaEmAndamento = useRef(false);
  useEffect(() => {
    if (estavaEmAndamento.current && !emAndamento) onRecarregar?.();
    estavaEmAndamento.current = emAndamento;
  }, [emAndamento, onRecarregar]);

  // A reconciliação depende da execução, não do status do par (que pode ter sido mudado à mão).
  const podeReconciliar =
    gestor &&
    (status === 'envio_indeterminado' ||
      (envio?.situacao === 'envio_indeterminado' && !envio.reconciliada_em));
  const previaValida =
    execucao?.situacao === 'previa_pronta' && !execucao.invalidada && !execucao.expirada;
  const podeConfirmar =
    gestor && status === 'pronto_para_envio' && previaValida && !enviando && canario?.saudavel === true;
  return (
    <div className="cad-robo" aria-label="Robô Excelsior">
      <p>
        <strong>Robô Excelsior</strong>{' '}
        {execucao ? (
          <span className={SITUACAO[execucao.situacao].cls}>{SITUACAO[execucao.situacao].label}</span>
        ) : null}
        {execucao?.motivo ? (
          <span className="cad-sub"> · {motivoTexto(execucao.motivo)}</span>
        ) : null}
      </p>
      {canario && !canario.saudavel ? (
        <div className="alert alert-error" role="alert">
          {canario.ultima_execucao
            ? `Robô bloqueado: o canário falhou em ${formatarDataHora(canario.ultima_execucao.executado_em)}.`
            : 'Robô bloqueado: o canário ainda não rodou.'}{' '}
          Os pares seguem pelo envio manual.
        </div>
      ) : null}
      {envio ? (
        <p>
          <span className={SITUACAO_ENVIO[envio.situacao].cls}>{SITUACAO_ENVIO[envio.situacao].label}</span>
          {envio.motivo ? <span className="cad-sub"> · {motivoTexto(envio.motivo)}</span> : null}
          <span className="cad-sub">
            {' '}
            · confirmado por {envio.aprovada_por_nome ?? '—'} em {formatarDataHora(envio.aprovada_em)}
            {envio.protocolo_seguradora ? ` · protocolo ${envio.protocolo_seguradora}` : ''}
            {envio.reconciliada_em ? ` · reconciliado em ${formatarDataHora(envio.reconciliada_em)}` : ''}
          </span>
        </p>
      ) : null}
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}
      {execucao === undefined && !erro ? (
        <p className="cad-sub" role="status">
          Carregando prévia…
        </p>
      ) : null}
      <div className="cad-acoes-form">
        {status === 'pronto_para_envio' && !ativo && !enviando ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={disparando}
            onClick={() => void disparar()}
          >
            {disparando ? 'Disparando…' : 'Disparar (preparar)'}
          </button>
        ) : null}
        {podeConfirmar ? (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogo('confirmar')}>
            Confirmar envio
          </button>
        ) : null}
        {podeReconciliar ? (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogo('reconciliar')}>
            Reconciliar
          </button>
        ) : null}
      </div>
      {execucao?.situacao === 'previa_pronta' && execucao.previa ? (
        <>
          {execucao.invalidada ? (
            <div className="alert alert-error" role="alert">
              Os dados mudaram depois da prévia: ela não vale mais. Dispare de novo.
            </div>
          ) : execucao.expirada ? (
            <div className="alert alert-error" role="alert">
              A prévia expirou (24 h). Dispare de novo.
            </div>
          ) : (
            <p className="cad-sub">
              Válida até {execucao.expira_em ? formatarDataHora(execucao.expira_em) : '—'} ·
              parou antes de &quot;Finalizar&quot;
            </p>
          )}
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">Prévia do envio à Excelsior</caption>
              <thead>
                <tr>
                  <th scope="col">Etapa</th>
                  <th scope="col">Campo</th>
                  <th scope="col">Como será enviado</th>
                </tr>
              </thead>
              <tbody>
                {execucao.previa.map((c) => (
                  <tr key={`${c.etapa}-${c.campo}`}>
                    <td>{c.etapa}</td>
                    <th scope="row">{c.campo}</th>
                    <td className="mono">{valorTexto(c)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="cad-sub mono" title="Hash da prévia">
            {execucao.previa_sha256?.slice(0, 16)}
          </p>
        </>
      ) : null}
      {dialogo === 'confirmar' && execucao?.previa_sha256 ? (
        <ConfirmarDialog
          parId={parId}
          execucaoId={execucao.id}
          hash={execucao.previa_sha256}
          onClose={() => setDialogo(null)}
          onFeito={() => void carregar()}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
      {dialogo === 'reconciliar' ? (
        <ReconciliarDialog
          parId={parId}
          onClose={() => setDialogo(null)}
          onFeito={() => {
            void carregar();
            onRecarregar?.();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
    </div>
  );
}

interface DialogoRoboProps {
  parId: string;
  onClose: () => void;
  onFeito: () => void;
  onUnauthorized: () => void;
}

function ConfirmarDialog({
  parId,
  execucaoId,
  hash,
  onClose,
  onFeito,
  onUnauthorized,
}: DialogoRoboProps & { execucaoId: string; hash: string }) {
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      await confirmarEnvio(parId, execucaoId, hash);
      onFeito();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const codigo = error instanceof ApiError ? (error.detail as RecusaEnvio | undefined) : undefined;
      setErro(codigo && codigo in RECUSA_ENVIO ? RECUSA_ENVIO[codigo] : mensagemErro(error, 'confirmar o envio'));
      onFeito();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <ModalDialog
      open
      title="Confirmar envio à Excelsior"
      description="O robô vai preencher o site de novo e clicar em Finalizar. Isso não pode ser desfeito."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={enviando}
            aria-busy={enviando}
            onClick={() => void confirmar()}
          >
            {enviando ? 'Confirmando…' : 'Confirmar envio'}
          </button>
        </>
      }
    >
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}
      <p>
        Você revisou a prévia campo a campo. O envio vale só para ela (hash{' '}
        <span className="mono">{hash.slice(0, 8)}</span>); se qualquer dado mudar, o robô para sem
        clicar.
      </p>
    </ModalDialog>
  );
}

function ReconciliarDialog({ parId, onClose, onFeito, onUnauthorized }: DialogoRoboProps) {
  const [para, setPara] = useState<'enviado' | 'pronto_para_envio' | ''>('');
  const [observacao, setObservacao] = useState('');
  const [protocolo, setProtocolo] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const formId = useId();
  const obsId = useId();
  const protoId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!para) {
      setErro('Escolha o que aconteceu na Excelsior.');
      return;
    }
    if (observacao.trim().length < 5) {
      setErro('Descreva o que foi conferido na Excelsior.');
      return;
    }
    setEnviando(true);
    setErro(null);
    try {
      await reconciliarEnvio(parId, {
        para,
        observacao: observacao.trim(),
        protocolo_seguradora: para === 'enviado' && protocolo.trim() ? protocolo.trim() : null,
      });
      onFeito();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErro(mensagemErro(error, 'reconciliar o envio', { observacao: 'Observação' }));
    } finally {
      setEnviando(false);
    }
  }

  return (
    <ModalDialog
      open
      title="Reconciliar envio indeterminado"
      description="O robô clicou em Finalizar sem confirmação do site. Confira na Excelsior antes de decidir."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={enviando} aria-busy={enviando}>
            {enviando ? 'Salvando…' : 'Reconciliar'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={(e) => void onSubmit(e)} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert">
            {erro}
          </div>
        ) : null}
        <fieldset className="cad-opcoes">
          <legend className="field-label">O que aconteceu</legend>
          <label className="cad-opcao">
            <input type="radio" name="para" checked={para === 'enviado'} onChange={() => setPara('enviado')} />
            <span>Confirmar que foi enviado</span>
          </label>
          <label className="cad-opcao">
            <input
              type="radio"
              name="para"
              checked={para === 'pronto_para_envio'}
              onChange={() => setPara('pronto_para_envio')}
            />
            <span>Não foi enviado — voltar para pronto para envio</span>
          </label>
        </fieldset>
        <div className="field">
          <label htmlFor={obsId} className="field-label">
            O que foi conferido na Excelsior
          </label>
          <textarea
            id={obsId}
            className="textarea"
            value={observacao}
            required
            onChange={(e) => setObservacao(e.target.value)}
          />
        </div>
        {para === 'enviado' ? (
          <div className="field">
            <label htmlFor={protoId} className="field-label">
              Protocolo na Excelsior (opcional)
            </label>
            <input
              id={protoId}
              className="input"
              value={protocolo}
              maxLength={100}
              onChange={(e) => setProtocolo(e.target.value)}
            />
          </div>
        ) : null}
      </form>
    </ModalDialog>
  );
}
