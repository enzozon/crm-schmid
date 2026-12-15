import type { Cartao, Catalogo, ItemFila, MotivoInfo, Motivos, NomeRobo, ResultadoRodada, Rodada, SituacaoFila } from './api';

export const NOME: Record<NomeRobo, string> = {
  excelsior: 'Excelsior',
  suhai: 'Suhai',
  bradesco_cadastro: 'Bradesco',
  mapfre: 'MAPFRE',
  bradesco: 'Coleta Bradesco',
  canario: 'Teste diário',
  backup: 'Cópia de segurança',
};

/** O que o robô faz; é também o que o disparo vai fazer. */
export const FUNCAO: Record<NomeRobo, string> = {
  excelsior: 'Prepara a prévia no site da Excelsior',
  suhai: 'Prepara a prévia no site da Suhai',
  bradesco_cadastro: 'Prepara a prévia no site do Bradesco',
  mapfre: 'Prepara a prévia do e-mail à MAPFRE',
  bradesco: 'Busca os relatórios no site do Bradesco',
  canario: 'Confere se o site da Excelsior mudou',
  backup: 'Guarda a cópia dos dados e documentos',
};

export const RESULTADO_RODADA: Record<ResultadoRodada, string> = {
  ok: 'Concluída',
  parcial: 'Com ressalva',
  erro: 'Falhou',
};

export const SITUACAO_FILA: Record<SituacaoFila, string> = {
  esperando: 'Esperando disparo',
  na_fila: 'Na fila',
  rodando: 'Rodando',
  previa_pronta: 'Prévia pronta',
  bloqueado: 'Bloqueado',
};

const MOTIVO_FILA: Record<string, string> = {
  sem_aceite: 'falta o corretor aceitar o termo da seguradora',
  status_invalido: 'o pedido não está pronto para envio',
  robo_indisponivel: 'não há robô para esta seguradora',
  ja_na_fila: 'já estava na fila',
  par_nao_encontrado: 'o pedido não está mais disponível',
  envio_sem_reconciliacao: 'há um envio sem confirmação; confira no site da seguradora e reconcilie no pedido',
};

/** Motivo da recusa em português; a API pode mandar o código ou a frase pronta. */
export function motivoFila(motivo: string, robo: NomeRobo, catalogo: Catalogo): string {
  return MOTIVO_FILA[motivo] ?? (catalogo[`${robo}.${motivo}`] ?? catalogo[motivo])?.titulo ?? motivo;
}

/** Por que o pedido voltou a esperar; null se a última preparação dele não falhou. */
export function falhaPreparo(item: ItemFila, robo: NomeRobo, catalogo: Catalogo): string | null {
  // prévia pronta de quem espera só venceu ou ficou com dados antigos
  if (item.situacao !== 'esperando' || !item.preparo_situacao || item.preparo_situacao === 'previa_pronta') return null;
  return item.preparo_motivo ? motivoFila(item.preparo_motivo, robo, catalogo) : 'o robô não registrou o motivo';
}

export function ehRobo(robo: string): robo is NomeRobo {
  return Object.hasOwn(NOME, robo);
}

export function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function contar(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`;
}

export const textoEsperando = (n: number) => contar(n, 'pedido esperando', 'pedidos esperando');

const FUSO = 'America/Sao_Paulo';
const DIA = new Intl.DateTimeFormat('en-CA', { timeZone: FUSO, year: 'numeric', month: '2-digit', day: '2-digit' });
const HORA = new Intl.DateTimeFormat('pt-BR', { timeZone: FUSO, hour: '2-digit', minute: '2-digit' });
const DIA_MES = new Intl.DateTimeFormat('pt-BR', { timeZone: FUSO, day: '2-digit', month: '2-digit' });

/** AAAA-MM-DD em São Paulo. */
export function diaEmSaoPaulo(quando = new Date()): string {
  return DIA.format(quando);
}

/** "Hoje, 11:06", "Ontem, 06:00", "Amanhã, 07:30" ou "13/12, 06:00". */
export function quando(iso: string, agora = new Date()): string {
  const data = new Date(iso);
  const diferenca = Math.round(
    (Date.parse(diaEmSaoPaulo(data)) - Date.parse(diaEmSaoPaulo(agora))) / 86_400_000,
  );
  const dia = { [-1]: 'Ontem', 0: 'Hoje', 1: 'Amanhã' }[diferenca] ?? DIA_MES.format(data);
  return `${dia}, ${HORA.format(data)}`;
}

export function haQuanto(iso: string, agora = Date.now()): string {
  const min = Math.max(0, Math.round((agora - new Date(iso).getTime()) / 60000));
  if (min < 1) return 'há menos de 1 min';
  if (min < 60) return `há ${min} min`;
  if (min < 1440) return `há ${Math.floor(min / 60)} h`;
  return `há ${contar(Math.floor(min / 1440), 'dia', 'dias')}`;
}

export function formatarDuracao(segundos: number): string {
  if (!Number.isFinite(segundos) || segundos < 0) return 'sem registro';
  const total = Math.round(segundos);
  if (total < 60) return `${total} s`;
  const min = Math.floor(total / 60);
  const seg = total % 60;
  if (min < 60) return seg > 0 ? `${min} min ${seg} s` : `${min} min`;
  const horas = Math.floor(min / 60);
  const minRest = min % 60;
  return minRest > 0 ? `${horas} h ${minRest} min` : `${horas} h`;
}

export function proximaVez(cartao: Cartao): string {
  if (cartao.estado === 'parado') return 'Quando voltar';
  return cartao.proxima_execucao ? quando(cartao.proxima_execucao) : 'Sem horário marcado';
}

export function textoSequencia(dias: number | null | undefined): string {
  if (dias === null || dias === undefined) return 'Sem histórico';
  return dias === 0 ? 'Falhou há pouco' : contar(dias, 'dia', 'dias');
}

/** Os robôs gravam resumos curtos e técnicos ("prévia: 1 par, previa_pronta"); aqui viram frase. */
export function fraseRodada({ resumo, resultado }: Pick<Rodada, 'resumo' | 'resultado'>): string {
  const ok = resultado === 'ok';
  if (/^prévia: 1 par\b/.test(resumo)) {
    return ok ? 'Preparou a prévia de 1 pedido.' : 'Não concluiu a prévia de 1 pedido.';
  }
  if (/^envio: 1 par\b/.test(resumo)) {
    return ok ? 'Enviou 1 pedido aprovado à seguradora.' : 'Não concluiu o envio de 1 pedido aprovado.';
  }
  const coleta = /^coleta \S+: (\d+) arquivo/.exec(resumo);
  if (coleta) {
    const arquivos = contar(Number(coleta[1]), 'arquivo baixado', 'arquivos baixados');
    return ok ? `Buscou os relatórios: ${arquivos}.` : `Não concluiu a busca dos relatórios: ${arquivos}.`;
  }
  const teste = /^canário: (\d+) de (\d+) ok/.exec(resumo);
  if (teste) return ok ? 'O site abriu e continua igual.' : 'O site não passou no teste.';
  if (/^backup diário:/.test(resumo)) return ok ? 'Guardou a cópia do dia.' : 'Não terminou a cópia do dia.';
  return resumo;
}

export function resolverMotivo(rodada: Rodada, motivos: Motivos): MotivoInfo | null {
  if (rodada.motivo) {
    const info = rodada.motivo_info ?? motivos[rodada.motivo];
    if (info) return info;
    return {
      titulo: rodada.motivo,
      explicacao: 'Sem explicação cadastrada.',
      acao: 'Consulte os prints da rodada e os erros recentes.',
    };
  }
  if (rodada.resultado !== 'ok') {
    return {
      titulo: rodada.resultado === 'parcial' ? 'A rodada terminou com ressalva.' : 'A rodada falhou.',
      explicacao: 'O robô não registrou o motivo.',
      acao: 'Consulte os prints da rodada e os erros recentes.',
    };
  }
  return null;
}
