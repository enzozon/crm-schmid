import { apiFetch } from './client';
import type { components } from './schema';

type Schemas = components['schemas'];

export type VinculoBase = Schemas['Vinculo'];
export type EstadoVinculo = VinculoBase['estado'];
export type SituacaoPlanilha = NonNullable<Schemas['SituacaoFicha']['situacao']>;
export type SituacaoCodigo = SituacaoPlanilha;
export type FiltroSituacao = SituacaoPlanilha | 'vazio';
export type CorretoraBase = Schemas['CorretoraBase'];
export type SusepAlerta = NonNullable<CorretoraBase['susep_alerta']>;
export type PaginaBase = Schemas['PaginaBase'];
export type SeguradoraBase = Schemas['Seguradora'];
export type SituacaoFicha = Schemas['SituacaoFicha'];
export type ContatoBase = Schemas['Contato'];
export type FichaBase = Schemas['Ficha'];
export type CandidatoRevisao = Schemas['Candidato'];
export type ItemRevisao = Schemas['ItemRevisao'];
export type FilaRevisao = Schemas['FilaRevisao'];
export type DecisaoEntrada = Schemas['DecisaoEntrada'];
export type AcaoRevisao = DecisaoEntrada['acao'];
export type DecisaoSaida = Schemas['DecisaoSaida'];
export type ErroLote = Schemas['ErroLote'];
export type LoteSaida = Schemas['LoteSaida'];
export type PedidosConcluidos = Schemas['PedidosConcluidos'];
export type SolicitacaoInativacao = Schemas['SolicitacaoInativacao'];
export type StatusInativacao = SolicitacaoInativacao['status'];
export type InativacaoDecisao = Schemas['InativacaoDecisao'];
export type ReceitaEntrada = Schemas['ReceitaEntrada'];
export type ReceitaSaida = Schemas['ReceitaSaida'];
export type ContatoCriar = Schemas['ContatoCriar'];
export type ContatoEditar = Schemas['ContatoEditar'];
export type VinculoEditar = Schemas['VinculoEditar'];

export interface ExportBaseCorretoresParams {
  busca?: string;
  seguradora?: string;
  situacoes?: FiltroSituacao[];
}

export interface ListBaseCorretoresParams extends ExportBaseCorretoresParams {
  pagina?: number;
  porPagina?: number;
}

export interface ListFilaRevisaoParams {
  tipo?: string;
  pagina?: number;
  porPagina?: number;
}

export interface SituacaoMeta {
  label: string;
  bg: string;
  fg: string;
  darkOutline?: boolean;
}

// Cores exatas da planilha aprovadas no v6
export const SITUACAO_META: Record<SituacaoCodigo, SituacaoMeta> = {
  em_processo: { label: 'Em processo', bg: '#ffe5a0', fg: '#473822' },
  cadastrado: { label: 'Cadastrado', bg: '#11734b', fg: '#ffffff' },
  nao_tem_interesse: { label: 'Não tem interesse', bg: '#b10202', fg: '#ffffff' },
  filial: { label: 'Filial', bg: '#0a53a8', fg: '#ffffff' },
  outra_assessoria: {
    label: 'Outra Assessoria',
    bg: '#473822',
    fg: '#ffe5a0',
    darkOutline: true,
  },
  sem_cadastro: { label: 'Sem cadastro', bg: '#ffcfc9', fg: '#b10202' },
  nao_aprovado: { label: 'Não aprovado', bg: '#3d3d3d', fg: '#ffffff', darkOutline: true },
  produtor: { label: 'Produtor', bg: '#5a3286', fg: '#ffffff' },
};

export const SITUACOES_ORDEM: readonly SituacaoPlanilha[] = [
  'em_processo',
  'cadastrado',
  'nao_tem_interesse',
  'filial',
  'outra_assessoria',
  'sem_cadastro',
  'nao_aprovado',
  'produtor',
] as const;

export function getSituacaoMeta(situacao: string | null | undefined): SituacaoMeta | null {
  if (!situacao) {
    return null;
  }
  if (Object.hasOwn(SITUACAO_META, situacao)) {
    return SITUACAO_META[situacao as SituacaoCodigo];
  }
  return null;
}

export const SUSEP_ALERTA_TOOLTIP: Record<SusepAlerta, string> = {
  suspensa: 'SUSEP suspensa',
  nao_encontrada: 'SUSEP não encontrada',
};

export const TIPO_REVISAO_LABEL: Record<string, string> = {
  match_nome: 'Match por nome',
  divergencia_status: 'Divergência de status',
  divergencia_receita: 'Divergência Receita',
  inativar_receita: 'Inativar (Receita)',
  divergencia_susep: 'Divergência SUSEP',
  susep_faltando: 'SUSEP faltando',
  sem_cnpj: 'Sem CNPJ',
  cnpj_invalido: 'CNPJ inválido',
  duplicado: 'Duplicado',
  contato_sem_corretor: 'Contato sem corretor',
  sumiu_da_planilha: 'Sumiu da planilha',
  atribuir_responsavel: 'Atribuir responsável',
  novo_no_portal: 'Nova no portal',
  saiu_do_portal: 'Saiu do portal',
};

const ACOES_PADRAO: Record<AcaoRevisao, string> = {
  aprovar: 'Aprovar',
  trocar: 'Trocar',
  nova: 'Nova',
  ignorar: 'Ignorar',
};
// spec 043: tipos da leitura dos portais mostram só as ações que valem, com nome próprio
const ACOES_POR_TIPO: Record<string, Partial<Record<AcaoRevisao, string>>> = {
  novo_no_portal: { nova: 'Criar cadastro', trocar: 'Ligar a existente', ignorar: 'Descartar' },
  saiu_do_portal: { aprovar: 'Marcar sem cadastro', ignorar: 'Manter' },
};

/** Rótulo do botão da ação para o tipo; null quando a ação não se aplica. */
export function rotuloAcaoRevisao(tipo: string, acao: AcaoRevisao): string | null {
  const proprias = ACOES_POR_TIPO[tipo];
  if (!proprias) return ACOES_PADRAO[acao];
  return proprias[acao] ?? null;
}

export function getTipoRevisaoLabel(tipo: string): string {
  return TIPO_REVISAO_LABEL[tipo] ?? tipo.replace(/_/g, ' ');
}

export const TROCA_POR_CORRETOR_TIPOS = new Set<string>([
  'match_nome',
  'contato_sem_corretor',
  'novo_no_portal',
]);

const ERRO_FILA_MENSAGEM: Record<string, string> = {
  item_inexistente: 'Item não encontrado na fila.',
  ja_resolvido: 'Este item já foi decidido.',
  conflito: 'Conflito ao aplicar a decisão.',
  sem_permissao: 'Apenas gestores podem decidir itens da fila.',
  decisao_invalida: 'Decisão inválida para este item. Verifique os dados informados.',
  decisao_nao_se_aplica: 'Esta ação não se aplica a este tipo de item.',
  corretor_indisponivel: 'A corretora selecionada não está disponível (precisa ser PJ com CNPJ).',
  decisao_final: 'Esta decisão é final e não pode ser desfeita.',
  alterado_depois:
    'Não dá para desfazer: os dados mudaram depois desta decisão.',
  corretor_anonimizado: 'Corretor anonimizado: a decisão não pode ser desfeita.',
  payload_invalido: 'Os dados do item estão incompletos para aplicar esta ação.',
};

export function formatarErroFila(codigo: string | undefined, fallback: string): string {
  if (!codigo) {
    return fallback;
  }
  return ERRO_FILA_MENSAGEM[codigo] ?? codigo;
}

export async function listBaseCorretores(
  params: ListBaseCorretoresParams = {},
  signal?: AbortSignal,
): Promise<PaginaBase> {
  const query = new URLSearchParams();
  const busca = params.busca?.trim();
  if (busca) {
    query.set('busca', busca);
  }
  if (params.seguradora) {
    query.set('seguradora', params.seguradora);
  }
  if (params.situacoes && params.situacoes.length > 0) {
    for (const sit of params.situacoes) {
      query.append('situacao', sit);
    }
  }
  if (params.pagina !== undefined) {
    query.set('pagina', String(params.pagina));
  }
  if (params.porPagina !== undefined) {
    query.set('por_pagina', String(params.porPagina));
  }
  const qs = query.toString();
  const response = await apiFetch(qs ? `/base-corretores?${qs}` : '/base-corretores', {
    method: 'GET',
    signal,
  });
  return (await response.json()) as PaginaBase;
}

export async function getFichaBaseCorretor(
  corretorId: string,
  signal?: AbortSignal,
): Promise<FichaBase> {
  const response = await apiFetch(`/base-corretores/${corretorId}`, {
    method: 'GET',
    signal,
  });
  return (await response.json()) as FichaBase;
}

export async function listSeguradorasBase(signal?: AbortSignal): Promise<SeguradoraBase[]> {
  const response = await apiFetch('/base-corretores/seguradoras', {
    method: 'GET',
    signal,
  });
  return (await response.json()) as SeguradoraBase[];
}

export async function listFilaRevisao(
  params: ListFilaRevisaoParams = {},
  signal?: AbortSignal,
): Promise<FilaRevisao> {
  const query = new URLSearchParams();
  if (params.tipo) {
    query.set('tipo', params.tipo);
  }
  if (params.pagina !== undefined) {
    query.set('pagina', String(params.pagina));
  }
  if (params.porPagina !== undefined) {
    query.set('por_pagina', String(params.porPagina));
  }
  const qs = query.toString();
  const response = await apiFetch(
    qs ? `/base-corretores/revisao?${qs}` : '/base-corretores/revisao',
    {
      method: 'GET',
      signal,
    },
  );
  return (await response.json()) as FilaRevisao;
}

export async function decidirItemRevisao(
  filaId: number,
  payload: DecisaoEntrada,
): Promise<DecisaoSaida> {
  const response = await apiFetch(`/base-corretores/revisao/${filaId}/decisao`, {
    method: 'POST',
    body: payload,
  });
  return (await response.json()) as DecisaoSaida;
}

export async function desfazerItemRevisao(filaId: number): Promise<void> {
  await apiFetch(`/base-corretores/revisao/${filaId}/desfazer`, {
    method: 'POST',
  });
}

export async function aprovarPreAprovadosRevisao(): Promise<LoteSaida> {
  const response = await apiFetch('/base-corretores/revisao/pre-aprovados/aprovar', {
    method: 'POST',
  });
  return (await response.json()) as LoteSaida;
}

export async function listInativacoes(
  status: StatusInativacao,
  signal?: AbortSignal,
): Promise<SolicitacaoInativacao[]> {
  const response = await apiFetch(`/base-corretores/inativacoes?status=${status}`, { signal });
  return (await response.json()) as SolicitacaoInativacao[];
}

export async function decidirInativacao(id: string, payload: InativacaoDecisao): Promise<void> {
  await apiFetch(`/base-corretores/inativacoes/${encodeURIComponent(id)}/decisao`, {
    method: 'POST',
    body: payload,
  });
}

export function buildExportBaseCorretoresPath(params: ExportBaseCorretoresParams = {}): string {
  const query = new URLSearchParams();
  const busca = params.busca?.trim();
  if (busca) {
    query.set('busca', busca);
  }
  if (params.seguradora) {
    query.set('seguradora', params.seguradora);
  }
  if (params.situacoes && params.situacoes.length > 0) {
    for (const sit of params.situacoes) {
      query.append('situacao', sit);
    }
  }
  const qs = query.toString();
  return qs ? `/base-corretores/exportar.xlsx?${qs}` : '/base-corretores/exportar.xlsx';
}

function triggerExcelDownload(blob: Blob, fallbackFilename: string, disposition: string | null): void {
  let filename = fallbackFilename;
  if (disposition) {
    const match = /filename\*?=(?:UTF-8''|")?([^";\n]+)"?/i.exec(disposition);
    if (match?.[1]) {
      try {
        filename = decodeURIComponent(match[1].trim());
      } catch {
        filename = match[1].trim();
      }
    }
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function exportarBaseCorretoresExcel(
  params: ExportBaseCorretoresParams = {},
): Promise<void> {
  const response = await apiFetch(buildExportBaseCorretoresPath(params), { method: 'GET' });
  const blob = await response.blob();
  const hoje = new Date().toISOString().slice(0, 10);
  triggerExcelDownload(
    blob,
    `base-digital-${hoje}.xlsx`,
    response.headers.get('Content-Disposition'),
  );
}

export async function consultarReceitaCnpj(
  cnpj: string,
  signal?: AbortSignal,
): Promise<ReceitaSaida> {
  const response = await apiFetch('/base-corretores/receita', {
    method: 'POST',
    body: { cnpj } satisfies ReceitaEntrada,
    signal,
  });
  return (await response.json()) as ReceitaSaida;
}

export async function criarContatoBase(
  corretorId: string,
  payload: ContatoCriar,
): Promise<ContatoBase> {
  const response = await apiFetch(`/base-corretores/${encodeURIComponent(corretorId)}/contatos`, {
    method: 'POST',
    body: payload,
  });
  return (await response.json()) as ContatoBase;
}

export async function editarContatoBase(
  corretorId: string,
  contatoId: string,
  payload: ContatoEditar,
): Promise<ContatoBase> {
  const response = await apiFetch(
    `/base-corretores/${encodeURIComponent(corretorId)}/contatos/${encodeURIComponent(contatoId)}`,
    {
      method: 'PATCH',
      body: payload,
    },
  );
  return (await response.json()) as ContatoBase;
}

export async function gravarVinculoBase(
  corretorId: string,
  seguradora: string,
  situacao: SituacaoPlanilha | null,
): Promise<PedidosConcluidos> {
  const response = await apiFetch(
    `/base-corretores/${encodeURIComponent(corretorId)}/vinculos/${encodeURIComponent(seguradora)}`,
    {
      method: 'PUT',
      body: { situacao } satisfies VinculoEditar,
    },
  );
  return (await response.json()) as PedidosConcluidos;
}

export function avisoPedidos({ pedidos_concluidos: n, pedidos_com_robo: r }: PedidosConcluidos) {
  return [
    n === 1 ? '1 pedido de cadastro concluído.' : n > 1 && `${n} pedidos de cadastro concluídos.`,
    r === 1
      ? '1 pedido continua aberto: robô em andamento.'
      : r > 1 && `${r} pedidos continuam abertos: robô em andamento.`,
  ]
    .filter(Boolean)
    .join(' ');
}
