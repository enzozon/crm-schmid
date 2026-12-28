import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { mensagemErro } from '../../components/cadastros/dialogos';
import { ElementoProvavel } from '../../components/ElementoProvavel';
import { ModalDialog } from '../../components/ModalDialog';
import { formatarDataHora } from '../../utils/documentos';
import { FaltasRobo, useConferenciaRobo, type Correcao } from './FaltasRobo';
import { PreviaMapfre } from './PreviaMapfre';
import { PreviaSuhai } from './PreviaSuhai';
import { PrintsPrevia } from './PrintsPrevia';
import { useCatalogo, type Catalogo } from '../robos/api';
import {
  MENSAGEM_LEITURA_OCUPADA,
  confirmarEnvio,
  dispararRobo,
  lerPrevia,
  lerRobosPedido,
  reconciliarEnvio,
  type CampoPrevia,
  type Canario,
  type ExecucaoRobo,
  type Finalizacao,
  type RecusaEnvio,
  type RecusaRobo,
  type ResumoParRobo,
  type ResumoRobosPedido,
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

export const SITUACAO_ENVIO: Record<Finalizacao['situacao'], { label: string; cls: string }> = {
  pendente: { label: 'Envio confirmado — na fila', cls: 'badge badge-warn' },
  rodando: { label: 'Enviando', cls: 'badge badge-warn' },
  enviado: { label: 'Enviado pelo robô', cls: 'badge badge-success' },
  envio_indeterminado: { label: 'Envio indeterminado', cls: 'badge badge-error' },
  abortada: { label: 'Envio interrompido sem clicar', cls: 'badge badge-warn' },
  cancelada: { label: 'Envio cancelado', cls: 'badge badge-neutral' },
  ja_cadastrado: { label: 'Já cadastrado — conferir', cls: 'badge badge-warn' },
  revisao_manual: { label: 'Revisão manual', cls: 'badge badge-warn' },
  // spec 038: o cadastro existe na Youse; disparar de novo só anexa o que falta
  faltam_documentos: { label: 'Cadastrada, faltam documentos', cls: 'badge badge-warn' },
};

// texto do catálogo da API + código cru, para facilitar o suporte; `robo` lê antes a entrada
// própria do robô (ex.: mapfre.sem_aceite), como a API faz
const guiaDe = (catalogo: Catalogo, codigo: string, robo?: string) =>
  (robo ? catalogo[`${robo}.${codigo}`] : undefined) ?? catalogo[codigo];

export const motivoTexto = (catalogo: Catalogo, codigo: string, robo?: string) => {
  const guia = guiaDe(catalogo, codigo, robo);
  return guia ? `${guia.titulo} (${codigo})` : codigo;
};

export type SeguradoraRobo = 'excelsior' | 'mapfre' | 'suhai' | 'bradesco' | 'zurich' | 'youse';
const NOME_ROBO: Record<SeguradoraRobo, string> = {
  youse: 'Youse',
  zurich: 'Zurich',
  excelsior: 'Excelsior',
  mapfre: 'MAPFRE',
  suhai: 'Suhai',
  bradesco: 'Bradesco',
};
// o catálogo do robô de cadastro do Bradesco é bradesco_cadastro.<motivo> ("bradesco" é a coleta)
const roboDoCatalogo = (s: SeguradoraRobo) => (s === 'bradesco' ? 'bradesco_cadastro' : s);

// Spec 027: sem envio pelo robô (revisão manual ou captcha), a equipe envia pelo formulário e marca
// "Enviado" com observação; o banco só libera nesses casos.
const MOTIVOS_CAPTCHA = new Set(['captcha_desafio', 'captcha_sem_resposta']);

// Revisão manual: o porquê em português. Os prazos são os do robô (backend/app/robos/excelsior.py);
// motivo fora do mapa usa a descrição do catálogo da API.
const MOTIVO_FALHA: Record<string, string> = {
  susep_consulta_lenta:
    'A consulta da SUSEP no site da Excelsior demorou mais que 120 s (em 3 tentativas): a etapa 2 abriu, mas o campo SUSEP continuou em "Aguardando consulta SUSEP".',
  susep_vazia:
    'O site da Excelsior terminou a consulta da SUSEP, mas o campo SUSEP ficou vazio: confira se a SUSEP da corretora está ativa e ligada ao CNPJ.',
  assessoria_nome_vazio:
    'O site da Excelsior não trouxe o nome da assessoria em 120 s (em 3 tentativas): a consulta do CNPJ da assessoria ficou lenta ou voltou vazia.',
  segunda_etapa_nao_abriu:
    'Depois do CNPJ, a etapa 2 do site da Excelsior não abriu em 120 s (em 3 tentativas): consulta lenta ou SUSEP recusada.',
  segunda_etapa_incompleta:
    'O site da Excelsior não liberou "Próximo" na etapa 2 em 30 s: algum campo obrigatório ficou vazio ou inválido.',
  timeout: 'O site da Excelsior demorou demais para responder (em 3 tentativas).',
  site_fora: 'O site da Excelsior não respondeu: fora do ar ou erro de rede (em 3 tentativas).',
  seletor: 'Um campo ou botão que o robô usa não apareceu no site da Excelsior: o layout pode ter mudado.',
  banco_nao_encontrado: 'O banco do pedido não apareceu na lista do site da Excelsior.',
  modo_atualizar: 'O site da Excelsior abriu em "Atualize seus dados": o CNPJ pode já ter cadastro.',
};

function motivoFalha(catalogo: Catalogo, codigo: string | null, robo: SeguradoraRobo): string {
  if (!codigo) return 'O robô parou sem informar o motivo.';
  const proprio = robo === 'excelsior' ? MOTIVO_FALHA[codigo] : undefined;
  return proprio ?? guiaDe(catalogo, codigo, roboDoCatalogo(robo))?.o_que_aconteceu ?? `O robô parou (${codigo}).`;
}

const RECUSA: Record<RecusaRobo | 'enviado_por_fora' | 'divergencia_bloqueia', string> = {
  robo_indisponivel: 'Não há robô para esta seguradora.',
  status_invalido: 'O par precisa estar em "Pronto para envio".',
  sem_aceite: 'Bloqueado: o pedido não tem aceite com a Ciência da Excelsior.',
  enviado_por_fora: 'Este par foi enviado por fora do CRM e não entra na fila do robô.',
  divergencia_bloqueia: 'Bloqueado: há divergência de CNPJ ou situação na Receita que impede o preparo.',
  ja_na_fila: 'O robô já está com este par na fila.',
  robo_pausado: 'O disparo deste robô está pausado. Um gestor pode voltar a ligar na página do robô.',
  robo_parado: 'O serviço deste robô está desligado. Nada entrou na fila.',
};

const RECUSA_ENVIO: Record<RecusaEnvio, string> = {
  homologacao_metlife_pendente: 'O envio MetLife aguarda homologação.',
  homologacao_zurich_pendente: 'O envio Zurich aguarda homologação com uma corretora autorizada.',
  hash_divergente: 'Os dados mudaram depois da prévia. Dispare o preparo de novo.',
  previa_expirada: 'A prévia expirou (24 h). Dispare o preparo de novo.',
  envio_real_desligado: 'O envio real da Excelsior está desligado na configuração.',
  canario_falhou: 'O canário está falhando: siga pelo envio manual.',
  sem_aceite_seguradora: 'O pedido não tem aceite com a Ciência da Excelsior.',
  execucao_em_andamento: 'Já há um envio em andamento ou sem reconciliar neste par.',
  transicao_invalida: 'O par precisa estar em "Pronto para envio".',
  robo_pausado: 'O disparo deste robô está pausado. Um gestor pode voltar a ligar na página do robô.',
};

const BUSCA: Record<string, string> = { true: 'achado', false: 'não achado', null: 'sem resposta' };
// Bradesco (spec 028, regra 11): sondagem do CNPJ no passo 2 aos 5 e aos 30 min
const SONDAGEM: Record<string, string> = { true: 'em andamento ou cadastrado', false: 'livre', null: 'consulta falhou' };

const POLL_INICIAL_MS = 3000;
const POLL_MAXIMO_MS = 30000;

function valorTexto({ valor: v }: CampoPrevia) {
  if (typeof v === 'boolean') return v ? 'Sim' : 'Não';
  if (Array.isArray(v)) return v.length > 0 ? v.join(', ') : '—';
  return v === '' ? '—' : v;
}

function execucaoAtiva(situacao: 'pendente' | 'rodando', motivo: string | null): ExecucaoRobo {
  return {
    id: '',
    etapa: 'preparar',
    situacao,
    motivo,
    previa: null,
    previa_sha256: null,
    config_versao: null,
    expira_em: null,
    expirada: false,
    invalidada: false,
    pedido_por_nome: null,
    criado_em: '',
    concluido_em: null,
    campos: [],
    prints: null,
    diagnostico: null,
  };
}

/** P8 (#390): lê situação de todos os robôs do pedido numa chamada e acompanha em andamento. */
export function useRobosPedido(
  pedidoId: string | null,
  {
    ativo,
    onUnauthorized,
    onTerminar,
  }: { ativo: boolean; onUnauthorized: () => void; onTerminar?: () => void },
): {
  resumo: ResumoRobosPedido | null;
  carregando: boolean;
  erro: boolean;
  recarregar: () => void;
} {
  const [resumo, setResumo] = useState<ResumoRobosPedido | null>(null);
  const [erro, setErro] = useState(false);
  const [versao, setVersao] = useState(0);

  const recarregar = useCallback(() => setVersao((n) => n + 1), []);

  const ler = useCallback(
    (signal?: AbortSignal) => {
      if (!ativo || !pedidoId) return Promise.resolve();
      return lerRobosPedido(pedidoId, signal).then(
        (dados) => {
          if (signal?.aborted) return;
          setResumo(dados);
          setErro(false);
        },
        (error: unknown) => {
          if (signal?.aborted || (error instanceof DOMException && error.name === 'AbortError')) return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized();
            return;
          }
          setErro(true);
        },
      );
    },
    [ativo, pedidoId, onUnauthorized],
  );

  useEffect(() => {
    if (!ativo || !pedidoId) return;
    const controller = new AbortController();
    void ler(controller.signal);
    return () => controller.abort();
  }, [ativo, pedidoId, versao, ler]);

  // ids dos pares com robô trabalhando; texto para o efeito só rodar quando o conjunto muda
  const paresAtivos = (resumo?.pares ?? [])
    .filter((p) =>
      [p.previa?.situacao, p.finalizacao?.situacao].some((x) => x === 'pendente' || x === 'rodando'),
    )
    .map((p) => p.par_id)
    .join(' ');
  const emAndamento = paresAtivos !== '';

  useEffect(() => {
    if (!ativo || !pedidoId || !emAndamento) return;
    const controller = new AbortController();
    let atraso = POLL_INICIAL_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let lendo = false; // uma leitura por vez: voltar à aba no meio dela não abre outro ciclo
    const lerEAgendar = (proximo: () => number) => {
      lendo = true;
      void ler(controller.signal).then(() => {
        lendo = false;
        if (controller.signal.aborted) return;
        atraso = proximo();
        agendar();
      });
    };
    const agendar = () => {
      timer = setTimeout(() => {
        if (document.hidden) agendar();
        else lerEAgendar(() => Math.min(atraso * 2, POLL_MAXIMO_MS));
      }, atraso);
    };
    const aoMudarVisibilidade = () => {
      if (document.hidden || lendo) return;
      if (timer !== undefined) clearTimeout(timer);
      lerEAgendar(() => POLL_INICIAL_MS);
    };
    document.addEventListener('visibilitychange', aoMudarVisibilidade);
    agendar();
    return () => {
      document.removeEventListener('visibilitychange', aoMudarVisibilidade);
      controller.abort();
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [ativo, pedidoId, emAndamento, ler]);

  // cada robô que termina recarrega o pedido, mesmo com outro ainda trabalhando
  const ativosAntes = useRef('');
  useEffect(() => {
    const agora = paresAtivos.split(' ');
    if (ativosAntes.current && ativosAntes.current.split(' ').some((id) => !agora.includes(id))) {
      onTerminar?.();
    }
    ativosAntes.current = paresAtivos;
  }, [paresAtivos, onTerminar]);

  return {
    resumo,
    carregando: ativo && Boolean(pedidoId) && resumo === null && !erro,
    erro,
    recarregar,
  };
}

export function RoboExcelsior({
  seguradora = 'excelsior',
  parId,
  pedidoId,
  status,
  origem,
  resumoPar,
  canarioResumo,
  carregandoResumo,
  erroResumo,
  onRecarregarResumo,
  onUnauthorized,
  onRecarregar,
  revisao = 0,
  onCorrigir,
  semMarcaAtiva = false,
}: {
  seguradora?: SeguradoraRobo;
  parId: string;
  pedidoId?: string;
  status: StatusPar;
  origem?: 'portal' | 'importado' | 'equipe';
  resumoPar?: ResumoParRobo;
  canarioResumo?: Canario | null;
  carregandoResumo?: boolean;
  erroResumo?: boolean;
  onRecarregarResumo?: () => void;
  onUnauthorized: () => void;
  onRecarregar?: () => void;
  /** Muda quando o pedido é recarregado: refaz a conferência. */
  revisao?: number;
  /** Só a tela do pedido sabe levar ao lugar da correção; sem ele não há conferência. */
  onCorrigir?: (correcao: Correcao) => void;
  /** #550: o pedido diz que nenhuma execução marca este par como já cadastrado. */
  semMarcaAtiva?: boolean;
}) {
  const { user } = useAuth();
  const catalogo = useCatalogo();
  const gestor = user?.papel === 'gestor';
  const nome = NOME_ROBO[seguradora];
  const mapfre = seguradora === 'mapfre';
  const suhai = seguradora === 'suhai';
  const bradesco = seguradora === 'bradesco';
  const zurich = seguradora === 'zurich';
  const youse = seguradora === 'youse';
  const geridoExterno = onRecarregarResumo !== undefined;
  const proprio = useRobosPedido(geridoExterno ? null : (pedidoId ?? null), {
    ativo: !geridoExterno && Boolean(pedidoId),
    onUnauthorized,
    onTerminar: onRecarregar,
  });
  const resumoEfetivo = geridoExterno
    ? resumoPar
    : proprio.resumo?.pares.find((p) => p.par_id === parId);
  const canario = geridoExterno
    ? (canarioResumo ?? null)
    : (proprio.resumo?.canarios[seguradora] ?? null);
  const envio = resumoEfetivo?.finalizacao ?? null;
  const carregandoEfetivo = geridoExterno ? Boolean(carregandoResumo) : proprio.carregando;
  const erroResumoEfetivo = geridoExterno ? Boolean(erroResumo) : proprio.erro;
  const recarregarResumoEfetivo = geridoExterno ? onRecarregarResumo : proprio.recarregar;

  const resumoPrevia = resumoEfetivo?.previa ?? null;
  const chavePrevia =
    resumoPrevia && resumoPrevia.situacao !== 'pendente' && resumoPrevia.situacao !== 'rodando'
      ? `${parId}:${resumoPrevia.execucao_id ?? ''}:${resumoPrevia.situacao}:${resumoPrevia.motivo ?? ''}:${String(resumoPrevia.valida ?? '')}`
      : null;

  const [previaState, setPreviaState] = useState<{
    chave: string;
    dados: ExecucaoRobo | null;
  } | null>(null);
  const [erroPrevia, setErroPrevia] = useState<string | null>(null);
  const [disparando, setDisparando] = useState(false);
  // Recusa `falta_dado` do disparo: vale até a conferência seguinte terminar.
  const [recusaFalta, setRecusaFalta] = useState<{ texto: string; na: unknown } | null>(null);
  const [dialogo, setDialogo] = useState<'confirmar' | 'reconciliar' | null>(null);

  useEffect(() => {
    if (!chavePrevia || previaState?.chave === chavePrevia) return;
    const controller = new AbortController();
    lerPrevia(parId, controller.signal)
      .then((dados) => {
        if (controller.signal.aborted) return;
        setPreviaState({ chave: chavePrevia, dados });
        setErroPrevia(null);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setErroPrevia('Não foi possível carregar a prévia do robô.');
      });
    return () => controller.abort();
  }, [chavePrevia, previaState?.chave, parId, onUnauthorized]);

  const execucao: ExecucaoRobo | null | undefined = carregandoEfetivo
    ? undefined
    : resumoPrevia === null
      ? null
      : resumoPrevia.situacao === 'pendente' || resumoPrevia.situacao === 'rodando'
        ? execucaoAtiva(resumoPrevia.situacao, resumoPrevia.motivo ?? null)
        : previaState?.chave === chavePrevia
          ? previaState.dados
          : erroPrevia
            ? null
            : undefined;


  // Retomada da Youse (só anexa) e robô trabalhando não são conferidos.
  const faltasId = useId();
  const conferencia = useConferenciaRobo(
    parId,
    Boolean(onCorrigir) &&
      (user?.papel === 'gestor' || user?.papel === 'administrativo') &&
      status === 'pronto_para_envio' &&
      !carregandoEfetivo &&
      // sem o resumo não se sabe se há execução ou retomada
      !(erroResumoEfetivo && !resumoEfetivo) &&
      envio?.situacao !== 'pendente' &&
      envio?.situacao !== 'rodando' &&
      !(envio?.situacao === 'faltam_documentos' && !envio.reconciliada_em) &&
      resumoPrevia?.situacao !== 'pendente' &&
      resumoPrevia?.situacao !== 'rodando',
    revisao,
    onUnauthorized,
  );

  async function disparar() {
    setDisparando(true);
    setErroPrevia(null);
    setRecusaFalta(null);
    try {
      await dispararRobo(parId);
      recarregarResumoEfetivo();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 503 && error.detail === 'ocupado') {
        setErroPrevia(MENSAGEM_LEITURA_OCUPADA);
        return;
      }
      const codigo = error instanceof ApiError ? (error.detail as keyof typeof RECUSA | undefined) : undefined;
      if (error instanceof ApiError && error.detail === 'falta_dado' && error.faltas?.length) {
        setRecusaFalta({
          texto: `Falta completar ou conferir: ${[...new Set(error.faltas)].join(', ')}.`,
          na: conferencia.resposta,
        });
        conferencia.refazer();
        return;
      }
      if (error instanceof ApiError && error.detail === 'conferencia_indisponivel') {
        setErroPrevia('Não foi possível conferir o pedido agora. Tente de novo.');
        return;
      }
      const textoBase =
        codigo === 'sem_aceite' && origem === 'equipe'
          ? 'Bloqueado: o pedido ainda não tem aceite da corretora para a Excelsior.'
          : codigo && codigo in RECUSA
            ? RECUSA[codigo]
            : null;
      setErroPrevia(textoBase ? textoBase.replace('Excelsior', nome) : 'Não foi possível disparar o robô.');
    } finally {
      setDisparando(false);
    }
  }

  const recusa =
    // num erro inesperado a recusa do servidor é a única pista do que falta: fica
    recusaFalta &&
    (!conferencia.resposta || conferencia.resposta === recusaFalta.na || conferencia.resposta.falhou)
      ? recusaFalta.texto
      : null;
  const erro =
    erroPrevia ?? recusa ?? (erroResumoEfetivo ? 'Não foi possível carregar a prévia do robô.' : null);

  const ativo = execucao?.situacao === 'pendente' || execucao?.situacao === 'rodando';
  const enviando = envio?.situacao === 'pendente' || envio?.situacao === 'rodando';
  const emAndamento = ativo || enviando;

  // A reconciliação depende da execução, não do status do par (que pode ter sido mudado à mão).
  // Youse (spec 038): o cadastro já existe e falta documento; disparar de novo só anexa
  const faltamDocumentos = envio?.situacao === 'faltam_documentos' && !envio.reconciliada_em;
  const podeReconciliar =
    gestor &&
    (status === 'envio_indeterminado' ||
      (envio?.situacao === 'envio_indeterminado' && !envio.reconciliada_em) ||
      faltamDocumentos);
  const previaValida =
    execucao?.situacao === 'previa_pronta' && !execucao.invalidada && !execucao.expirada;
  const podeConfirmar =
    !zurich &&
    !youse &&
    !faltamDocumentos &&
    gestor &&
    status === 'pronto_para_envio' &&
    previaValida &&
    !enviando &&
    canario?.saudavel === true;
  // #550: execução que dizia "já cadastrado" e não marca mais (descartada ou superada)
  const semEfeito = (x: { situacao: string; motivo?: string | null }) =>
    semMarcaAtiva && (x.situacao === 'ja_cadastrado' || x.motivo === 'ja_cadastrado');
  const marcaSemEfeito = <span className="badge badge-neutral">Marca “já cadastrado” sem efeito</span>;
  return (
    <div className="cad-robo" aria-label={`Robô ${nome}`}>
      <p>
        <strong>Robô {nome}</strong>{' '}
        {execucao ? (
          semEfeito(execucao) ? (
            marcaSemEfeito
          ) : (
            <span className={SITUACAO[execucao.situacao].cls}>{SITUACAO[execucao.situacao].label}</span>
          )
        ) : null}
        {execucao?.motivo && !semEfeito(execucao) ? (
          <span className="cad-sub"> · {motivoTexto(catalogo, execucao.motivo, roboDoCatalogo(seguradora))}</span>
        ) : null}
      </p>
      {zurich ? (
        <p className="cad-sub" role="status">
          Preparação documental. O envio ao portal aguarda a homologação com uma corretora autorizada.
        </p>
      ) : null}
      {youse && <p className="cad-sub">O envio real à Youse aguarda homologação.</p>}
      {faltamDocumentos ? (
        <p className="cad-sub" role="status">
          O cadastro já existe na Youse. Reenvie só os anexos que faltam ou confira no portal antes de
          reconciliar.
        </p>
      ) : null}
      {!zurich && canario && !canario.saudavel ? (
        <div className="alert alert-error" role="alert">
          {canario.ultima_execucao
            ? `Robô bloqueado: o canário falhou em ${formatarDataHora(canario.ultima_execucao.executado_em)}.`
            : 'Robô bloqueado: o canário ainda não rodou.'}{' '}
          Os pares seguem pelo envio manual.
        </div>
      ) : null}
      {envio ? (
        <p>
          {semEfeito(envio) ? (
            marcaSemEfeito
          ) : (
            <span className={SITUACAO_ENVIO[envio.situacao].cls}>{SITUACAO_ENVIO[envio.situacao].label}</span>
          )}
          {envio.motivo && !semEfeito(envio) ? (
            <span className="cad-sub"> · {motivoTexto(catalogo, envio.motivo, roboDoCatalogo(seguradora))}</span>
          ) : null}
          <span className="cad-sub">
            {' '}
            · confirmado por {envio.aprovada_por_nome ?? '—'} em {formatarDataHora(envio.aprovada_em)}
            {envio.protocolo_seguradora
              ? ` · ${mapfre ? 'Message-ID' : 'protocolo'} ${envio.protocolo_seguradora}`
              : ''}
            {envio.reconciliada_em ? ` · reconciliado em ${formatarDataHora(envio.reconciliada_em)}` : ''}
          </span>
        </p>
      ) : null}
      {envio?.reconciliacao_busca?.length ? (
        <p className="cad-sub" role="status">
          {bradesco ? 'Sondagens do CNPJ no Bradesco' : youse ? 'Consultas do CNPJ na Youse' : 'Buscas do e-mail em Enviados'}:{' '}
          {envio.reconciliacao_busca
            .map((b) => `${(bradesco ? SONDAGEM : BUSCA)[String(b.achado)]} às ${formatarDataHora(b.em)}`)
            .join(' · ')}
        </p>
      ) : null}
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
          {erroResumoEfetivo ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={recarregarResumoEfetivo}>
              Ler o resumo do robô de novo
            </button>
          ) : null}
        </div>
      ) : null}
      {execucao === undefined && !erro ? (
        <p className="cad-sub" role="status">
          Carregando prévia…
        </p>
      ) : null}
      {onCorrigir ? (
        <FaltasRobo
          id={faltasId}
          nome={nome}
          resposta={conferencia.resposta}
          conferindo={conferencia.conferindo}
          podeConfigurar={gestor}
          onTentar={conferencia.refazer}
          onCorrigir={onCorrigir}
        />
      ) : null}
      <div className="cad-acoes-form">
        {status === 'pronto_para_envio' && !faltamDocumentos && !ativo && !enviando ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={disparando || conferencia.faltas.length > 0}
            aria-describedby={conferencia.faltas.length > 0 ? faltasId : undefined}
            onClick={() => void disparar()}
          >
            {disparando
              ? 'Disparando…'
              : mapfre
                ? 'Preparar e-mail'
                : bradesco
                  ? 'Preparar cadastro'
                  : 'Disparar (preparar)'}
          </button>
        ) : null}
        {status === 'pronto_para_envio' && faltamDocumentos && !emAndamento ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={disparando}
            onClick={() => void disparar()}
          >
            {disparando ? 'Reenviando…' : 'Reenviar anexos que faltam'}
          </button>
        ) : null}
        {podeConfirmar ? (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogo('confirmar')}>
            {mapfre ? 'Aprovar e enviar e-mail' : bradesco ? 'Aprovar e enviar ao Bradesco' : 'Confirmar envio'}
          </button>
        ) : null}
        {podeReconciliar ? (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogo('reconciliar')}>
            Reconciliar
          </button>
        ) : null}
      </div>
      {suhai &&
      status === 'pronto_para_envio' &&
      (execucao?.situacao === 'revisao_manual' ||
        (envio?.situacao === 'abortada' && MOTIVOS_CAPTCHA.has(envio.motivo ?? ''))) ? (
        <p className="cad-sub" role="status">
          Envio manual liberado: preencha o formulário da Suhai e marque o par como &quot;Enviado&quot;
          com uma observação.
        </p>
      ) : null}
      {execucao &&
      (execucao.situacao === 'revisao_manual' ||
        execucao.situacao === 'bloqueado' ||
        execucao.situacao === 'erro') ? (
        <section className="cad-robo-falha" aria-label="Por que o robô parou">
          {execucao.campos?.length ? (
            <ul>
              {execucao.campos.map((c) => (
                <li key={`${c.campo}-${c.rotulo}`}>
                  <strong>{c.rotulo}:</strong> {c.problema} {c.como_corrigir}
                </li>
              ))}
            </ul>
          ) : semEfeito(execucao) ? null : (
            <p>{motivoFalha(catalogo, execucao.motivo, seguradora)}</p>
          )}
          {execucao.diagnostico ? (
            <>
              <p className="cad-sub">Análise automática: {execucao.diagnostico.explicacao_pt}</p>
              <ElementoProvavel elemento={execucao.diagnostico.elemento_provavel} />
            </>
          ) : null}
          {execucao.prints?.length ? (
            <PrintsPrevia
              key={execucao.id}
              execucaoId={execucao.id}
              prints={execucao.prints}
              titulo={`Prints da execução do robô ${nome} (clique para ampliar)`}
              rotuloSecao="Prints da falha"
              roboNome={nome}
              situacao="bloqueio"
            />
          ) : null}
        </section>
      ) : null}
      {execucao &&
      execucao.situacao !== 'revisao_manual' &&
      execucao.situacao !== 'bloqueado' &&
      execucao.situacao !== 'erro' &&
      !(execucao.situacao === 'previa_pronta' && execucao.previa) &&
      execucao.prints?.length ? (
        <PrintsPrevia
          key={execucao.id}
          execucaoId={execucao.id}
          prints={execucao.prints}
          titulo={`Prints do site da ${nome} (clique para ampliar)`}
          rotuloSecao="Prints da execução"
          roboNome={nome}
          situacao={execucao.situacao}
        />
      ) : null}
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
              Válida até {execucao.expira_em ? formatarDataHora(execucao.expira_em) : '—'} ·{' '}
              {mapfre
                ? 'nada foi enviado ainda'
                : suhai
                  ? 'parou antes de "Enviar Cadastro", sem anexar nada'
                  : bradesco
                    ? 'parou antes de "Validar", sem anexar nada'
                    : youse
                      ? 'parou antes de "PRÓXIMO", sem cadastrar nem anexar nada'
                      : 'parou antes de "Finalizar"'}
            </p>
          )}
          {execucao.prints?.length ? (
            <PrintsPrevia
              key={execucao.id}
              execucaoId={execucao.id}
              prints={execucao.prints}
              roboNome={nome}
              situacao="prévia pronta"
            />
          ) : null}
          {mapfre ? (
            <PreviaMapfre previa={execucao.previa} />
          ) : suhai || bradesco ? (
            <PreviaSuhai previa={execucao.previa} seguradora={seguradora} />
          ) : (
            <div className="table-scroll">
              <table className="data-table">
                <caption className="sr-only">Prévia do envio à {nome}</caption>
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
          )}
          <p className="cad-sub mono" title="Hash da prévia">
            {execucao.previa_sha256?.slice(0, 16)}
          </p>
        </>
      ) : null}
      {dialogo === 'confirmar' && execucao?.previa_sha256 ? (
        <ConfirmarDialog
          seguradora={seguradora}
          parId={parId}
          execucaoId={execucao.id}
          hash={execucao.previa_sha256}
          onClose={() => setDialogo(null)}
          onFeito={recarregarResumoEfetivo}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
      {dialogo === 'reconciliar' ? (
        <ReconciliarDialog
          seguradora={seguradora}
          parId={parId}
          jaCriado={faltamDocumentos}
          onClose={() => setDialogo(null)}
          onFeito={() => {
            recarregarResumoEfetivo();
            onRecarregar?.();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
    </div>
  );
}

interface DialogoRoboProps {
  seguradora: SeguradoraRobo;
  parId: string;
  onClose: () => void;
  onFeito: () => void;
  onUnauthorized: () => void;
}

function ConfirmarDialog({
  seguradora,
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
      setErro(
        codigo && codigo in RECUSA_ENVIO
          ? RECUSA_ENVIO[codigo].replace('Excelsior', NOME_ROBO[seguradora])
          : mensagemErro(error, 'confirmar o envio'),
      );
      onFeito();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <ModalDialog
      open
      title={`Confirmar envio à ${NOME_ROBO[seguradora]}`}
      description={
        seguradora === 'mapfre'
          ? 'O robô vai enviar o e-mail com os 4 anexos pela caixa configurada. Isso não pode ser desfeito.'
          : seguradora === 'suhai'
            ? 'O robô vai preencher o formulário de novo, anexar os documentos e clicar em Enviar Cadastro. Se aparecer desafio de captcha, nada é enviado e o envio fica manual. Isso não pode ser desfeito.'
            : seguradora === 'bradesco'
              ? 'O robô vai preencher o "Seja um corretor" de novo, anexar os documentos, salvar os sócios, clicar em Validar e depois em Salvar. Isso não pode ser desfeito.'
            : 'O robô vai preencher o site de novo e clicar em Finalizar. Isso não pode ser desfeito.'
      }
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

function ReconciliarDialog({
  seguradora,
  parId,
  jaCriado = false,
  onClose,
  onFeito,
  onUnauthorized,
}: DialogoRoboProps & { jaCriado?: boolean }) {
  const nome = NOME_ROBO[seguradora];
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
      setErro(`Escolha o que aconteceu na ${nome}.`);
      return;
    }
    if (observacao.trim().length < 5) {
      setErro(`Descreva o que foi conferido na ${nome}.`);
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
      title={jaCriado ? 'Concluir cadastro com documentos conferidos' : 'Reconciliar envio indeterminado'}
      description={
        jaCriado
          ? 'O cadastro já existe na Youse. Confira no portal se os três documentos estão lá antes de marcar como enviado. Ele não volta para "não enviado".'
          : seguradora === 'youse'
            ? 'O robô pediu o cadastro sem confirmação. Procure o CNPJ na lista de corretoras da Youse antes de decidir.'
            : seguradora === 'mapfre'
          ? 'O robô pediu o envio do e-mail sem confirmação. Confira a pasta Enviados da caixa antes de decidir.'
          : seguradora === 'suhai'
            ? 'O robô enviou o cadastro sem confirmação do formulário. Confirme com a Suhai antes de decidir.'
            : seguradora === 'bradesco'
              ? 'O robô clicou em Salvar sem ver o protocolo. Confira as sondagens abaixo e o e-mail da corretora antes de decidir.'
            : 'O robô clicou em Finalizar sem confirmação do site. Confira na Excelsior antes de decidir.'
      }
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
          {jaCriado ? null : (
            <label className="cad-opcao">
              <input
                type="radio"
                name="para"
                checked={para === 'pronto_para_envio'}
                onChange={() => setPara('pronto_para_envio')}
              />
              <span>Não foi enviado — voltar para pronto para envio</span>
            </label>
          )}
        </fieldset>
        <div className="field">
          <label htmlFor={obsId} className="field-label">
            O que foi conferido na {nome}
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
              Protocolo na {nome} (opcional)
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
