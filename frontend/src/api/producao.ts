import { ApiError, getApiBaseUrl } from './client';

/**
 * Contrato manual da API de Produção Bradesco conforme docs/specs/007-producao-bradesco.md.
 * Quando a API real (T4) gerar backend/openapi.json, este arquivo migrará para schema.d.ts.
 */

export type FonteProducao = 'mapa_pdf' | 'bi_xlsx' | 'premio_aceito_xls' | 'api_bradesco';
export type PeriodoProducao = 'mes' | 'ano';
export type ProdutoProducao = 'auto' | 'residencial' | 'demais_re';
export type ProdutoRamoInterno = ProdutoProducao | 're_sem_classificacao';
export type SituacaoImportacao = 'previa' | 'ativo' | 'substituido' | 'descartado';
export type ModoComparativo = 'proporcional' | 'ano_cheio';
export type StatusComparativo = 'cresceu' | 'caiu' | 'nova' | 'parou' | 'indisponivel';
export type EscopoProducao = 'grupo' | 'carteira';

export interface ReferenciaItem {
  referencia: string; // YYYY-MM-DD
  fonte: FonteProducao;
  importado_em: string;
}

export interface CompetenciaItem {
  competencia: string; // YYYY-MM-DD (1º dia do mês)
  importado_em: string;
}

export interface ReferenciasProducao {
  mapa: ReferenciaItem[];
  bi: ReferenciaItem[];
  premio: CompetenciaItem[];
  atual: ReferenciaItem | null;
}

export interface ValorComFonte {
  valor: number;
  fonte: FonteProducao | null;
}

export interface VisaoGeralKpis {
  realizado: ValorComFonte | null;
  objetivo: ValorComFonte | null;
  pct_real_obj: ValorComFonte | null; // pontos percentuais como vêm da fonte (ex.: 115.4)
  itens: ValorComFonte | null;
  ticket_medio: number | null;
  corretoras_ativas: number;
  corretoras_total: number;
  corretoras_negativas: number;
  premio_aceito: number | null;
  premio_aceito_variacao_pct: number | null; // pontos percentuais contra competência anterior
  premio_aceito_anterior_competencia: string | null;
  total_competencias_pa: number;
  total_parcelas_pa: number;
}

export interface RankingCorretoraItem {
  corretor_id: string | null;
  chave_origem: string;
  nome: string;
  vinculado: boolean;
  auto: number;
  residencial: number;
  demais_re: number;
  total: number;
  itens: number | null;
  fonte: FonteProducao | null;
}

export interface MixProdutoItem {
  produto: ProdutoProducao;
  valor: number;
  pct: number; // pontos percentuais (0..100)
  fonte: FonteProducao | null;
}

export interface ParetoPonto {
  ordem: number;
  corretor_id: string | null;
  nome: string;
  acumulado_pct: number; // pontos percentuais (0..100)
}

export interface ParetoDados {
  n80: number;
  total_positivas: number;
  pontos: ParetoPonto[];
}

export interface HeatmapLinha {
  corretor_id: string | null;
  nome: string;
  auto: number | null;
  residencial: number | null;
  demais_re: number | null;
}

export interface TreemapCorretoraItem {
  corretor_id: string | null;
  nome: string;
  valor: number;
}

export interface TreemapProdutoGrupo {
  produto: ProdutoProducao;
  total: number;
  itens: TreemapCorretoraItem[];
}

export interface InsightProducao {
  codigo: string;
  icone: string;
  texto: string;
}

export interface AlertaProducao {
  corretor_id: string | null;
  chave_origem: string;
  nome: string;
  tipo: 'producao_negativa' | 'queda_premio_aceito';
  valor: number;
  detalhe: string;
  severidade: 'bad' | 'warn';
}

export interface VisaoGeralProducao {
  referencia: string | null;
  atualizado_ate: string | null;
  periodo: PeriodoProducao;
  competencia_pa: string | null;
  escopo: EscopoProducao;
  tem_pel: boolean;
  tem_pa: boolean;
  kpis: VisaoGeralKpis;
  ranking: RankingCorretoraItem[];
  mix: MixProdutoItem[];
  pareto: ParetoDados;
  heatmap: HeatmapLinha[];
  treemap: TreemapProdutoGrupo[];
  insights: InsightProducao[];
  alertas: AlertaProducao[];
}

export interface EvolucaoPonto {
  competencia: string; // YYYY-MM-DD (1º dia do mês)
  auto: number;
  re: number;
}

export interface EvolucaoProducao {
  serie: EvolucaoPonto[];
}

export type StatusLinhaCorretora = 'normal' | 'negativa' | 'fora_pel' | 'nao_vinculada';

export interface LinhaCorretora {
  corretor_id: string | null;
  chave_origem: string;
  nome: string;
  documento_mascarado: string | null;
  vinculado: boolean;
  tem_pel: boolean;
  auto: number | null;
  residencial: number | null;
  demais_re: number | null;
  total: number | null;
  itens: number | null;
  pct_real_obj: number | null; // Mapa (pontos percentuais)
  pct_obj_grupo_bi: number | null; // BI (participação sobre o objetivo do grupo)
  fonte_pel: FonteProducao | null;
  premio_aceito: number | null;
  sparkline: number[];
  status: StatusLinhaCorretora;
}

export interface ListaCorretorasProducao {
  itens: LinhaCorretora[];
  total: number;
  referencia: string | null;
  periodo: PeriodoProducao;
  competencia_pa: string | null;
  tem_pel: boolean;
  tem_pa: boolean;
  usa_pct_grupo_bi: boolean;
}

export interface FichaCorretoraKpis {
  realizado_mes: number | null;
  realizado_ano: number | null;
  itens_mes: number | null;
  itens_ano: number | null;
  pct_real_obj_mes: number | null;
  pct_real_obj_ano: number | null;
  premio_aceito_atual: number | null;
  competencia_pa_atual: string | null;
  premio_aceito_acumulado: number | null;
  total_competencias_pa: number;
}

export interface FichaProdutoLinha {
  produto: ProdutoProducao;
  mes: number;
  ano: number;
  fonte: FonteProducao | null;
}

export interface FichaCorretoraProducao {
  corretor_id: string;
  nome: string;
  documento: string | null;
  posicao_ranking: number | null;
  total_ranking: number | null;
  referencia: string | null;
  fonte_pel: FonteProducao | null;
  tem_pel: boolean;
  tem_pa: boolean;
  kpis: FichaCorretoraKpis;
  por_produto: FichaProdutoLinha[];
}

export interface ParcelaAceita {
  id: number;
  apolice: string | null;
  item: string | null;
  endosso: string | null;
  ramo: string | null;
  ramo_interno: string | null;
  parcela: string | null;
  segurado_nome: string | null;
  premio: number;
}

export interface ConsultaParcelasRequest {
  competencia: string;
  busca?: string;
  pagina: number;
}

export interface ConsultaParcelasResponse {
  itens: ParcelaAceita[];
  total: number;
  pagina: number;
  por_pagina: number;
  resumo: {
    parcelas: number;
    apolices: number;
    premio_total: number;
  };
}

export interface ComparativoKpis {
  realizado_atual: number;
  realizado_base: number | null;
  variacao_pct: number | null;
  realizado_ano_anterior_cheio: number | null;
  pct_atingido_ano_anterior: number | null;
  realizado_mes_atual: number | null;
  variacao_mes_pct: number | null;
  itens_atual: number | null;
  itens_base: number | null;
  variacao_itens_pct: number | null;
  pct_real_obj_atual: number | null;
  pct_real_obj_mes: number | null;
  pct_real_obj_anterior: number | null;
}

export interface ComparativoProdutoItem {
  produto: ProdutoProducao;
  valor_base: number | null;
  valor_atual: number;
  variacao_pct: number | null;
}

export interface ComparativoVariacaoItem {
  corretor_id: string | null;
  nome: string;
  valor_base: number | null;
  valor_atual: number;
  diferenca: number;
  variacao_pct: number | null;
  base_estimada: boolean;
}

export interface LinhaComparativo {
  corretor_id: string | null;
  chave_origem: string;
  nome: string;
  vinculado: boolean;
  valor_anterior_cheio: number | null;
  valor_base: number | null;
  valor_atual: number;
  diferenca: number | null;
  variacao_pct: number | null;
  itens_atual: number | null;
  base_estimada: boolean;
  base_indisponivel: boolean;
  status: StatusComparativo | null;
}

export interface ComparativoProducao {
  referencia: string;
  ano_anterior: number;
  ano_atual: number;
  modo: ModoComparativo;
  permite_ano_cheio: boolean;
  usa_crescimento_oficial: boolean;
  nota_metodo: string;
  escopo: EscopoProducao;
  contagens: {
    cresceu: number;
    caiu: number;
    nova: number;
    parou: number;
    indisponivel: number;
  };
  kpis: ComparativoKpis;
  por_produto: ComparativoProdutoItem[];
  altas_quedas: ComparativoVariacaoItem[];
  linhas: LinhaComparativo[];
}

export interface TotalConfereItem {
  periodo: PeriodoProducao;
  produto: ProdutoProducao | 'total';
  soma_corretores: number;
  total_grupo: number;
  confere: boolean;
}

export interface CandidatoVinculo {
  corretor_id: string;
  nome: string;
}

export interface NaoVinculadoPrevia {
  linha_origem: number;
  chave_origem: string;
  nome_origem: string;
  documento: string | null;
  motivo: string;
  candidatos: CandidatoVinculo[];
}

export interface SnapshotSubstituidoInfo {
  id: string;
  referencia: string;
  importado_em: string;
  arquivo_nome: string | null;
}

export interface PreviaImportacao {
  id: string;
  fonte: FonteProducao;
  referencia: string | null;
  arquivo_nome: string;
  arquivo_bytes: number;
  contagens: {
    corretoras: number;
    linhas: number;
    parcelas: number;
  };
  soma: number;
  total_confere: 'nao_aplicavel' | TotalConfereItem[];
  estrutura_completa: boolean;
  substitui: SnapshotSubstituidoInfo | null;
  expira_em: string;
  nao_vinculados: NaoVinculadoPrevia[];
  duplicatas: number;
  avisos: string[];
}

export interface ConfirmarImportacaoRequest {
  referencia?: string;
  substitui_esperado: string | null;
  vinculos: Array<{ linha_origem: number; corretor_id: string }>;
  forcar_motivo?: string;
}

export interface ImportacaoResumo {
  corretoras?: number;
  linhas?: number;
  parcelas?: number;
  soma?: number;
  total_confere?: 'nao_aplicavel' | TotalConfereItem[];
  avisos?: string[];
}

export interface ImportacaoItem {
  id: string;
  fonte: FonteProducao;
  referencia: string | null;
  situacao: SituacaoImportacao;
  arquivo_nome: string | null;
  arquivo_bytes: number | null;
  importado_por_nome: string | null;
  importado_em: string;
  confirmado_em: string | null;
  forcar_motivo: string | null;
  resumo: ImportacaoResumo;
}

export interface ListaImportacoes {
  itens: ImportacaoItem[];
  total: number;
}

export interface VinculoProducao {
  chave_origem: string;
  corretor_id: string;
  corretor_nome: string;
  criado_em: string;
}

export interface SalvarVinculoRequest {
  chave_origem: string;
  corretor_id: string;
  importacoes: string[];
}

export interface SalvarVinculoResponse {
  vinculo: VinculoProducao;
  linhas_alteradas: number;
}

export interface NaoVinculadoItem {
  chave_origem: string;
  linha_origem: number;
  nome_origem: string;
  documento: string | null;
  realizado_ano: number | null;
  premio_pa: number | null;
}

export interface RamoInternoItem {
  codigo: number;
  produto: ProdutoRamoInterno;
}

export interface FiltrosProducaoComuns {
  referencia?: string;
  periodo?: PeriodoProducao;
  produto?: ProdutoProducao;
  competencia_pa?: string;
  busca?: string;
}

export interface ListCorretorasProducaoParams extends FiltrosProducaoComuns {
  ordem?: string;
}

export interface ComparativoProducaoParams {
  referencia?: string;
  modo?: ModoComparativo;
  produto?: ProdutoProducao;
  busca?: string;
}

export interface EvolucaoProducaoParams {
  produto?: ProdutoProducao;
  corretor_id?: string;
}

export interface ListImportacoesParams {
  fonte?: FonteProducao;
  pagina?: number;
}

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

async function parseErrorDetail(response: Response): Promise<string | undefined> {
  try {
    const text = await response.text();
    if (!text) return undefined;
    const parsed: unknown = JSON.parse(text);
    if (typeof parsed === 'object' && parsed !== null && 'detail' in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === 'string') return detail;
      if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0];
        if (typeof first === 'object' && first !== null && 'msg' in first) {
          const msg = (first as { msg: unknown }).msg;
          if (typeof msg === 'string' && msg.trim().length > 0) {
            return msg.replace(/^Value error,\s*/i, '');
          }
        }
      }
    }
  } catch {
    return undefined;
  }
  return undefined;
}

async function producaoFetch(
  path: string,
  options: {
    method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
    body?: unknown;
    formData?: FormData;
    signal?: AbortSignal;
  } = {},
): Promise<Response> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = {};

  if (!SAFE_METHODS.has(method)) {
    headers['X-Requested-With'] = 'crm';
  }

  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }

  const response = await fetch(`${getApiBaseUrl()}${path}`, {
    method,
    credentials: 'include',
    headers,
    body,
    signal: options.signal,
  });

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail ?? `Erro HTTP ${response.status}`, { detail });
  }

  return response;
}

function buildComunsQuery(params: FiltrosProducaoComuns): URLSearchParams {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.periodo) query.set('periodo', params.periodo);
  if (params.produto) query.set('produto', params.produto);
  if (params.competencia_pa) query.set('competencia_pa', params.competencia_pa);
  const busca = params.busca?.trim();
  if (busca) query.set('busca', busca);
  return query;
}

export async function getReferenciasProducao(signal?: AbortSignal): Promise<ReferenciasProducao> {
  const res = await producaoFetch('/producao/referencias', { method: 'GET', signal });
  return (await res.json()) as ReferenciasProducao;
}

export async function getVisaoGeralProducao(
  params: FiltrosProducaoComuns = {},
  signal?: AbortSignal,
): Promise<VisaoGeralProducao> {
  const qs = buildComunsQuery(params).toString();
  const res = await producaoFetch(qs ? `/producao/visao-geral?${qs}` : '/producao/visao-geral', {
    method: 'GET',
    signal,
  });
  return (await res.json()) as VisaoGeralProducao;
}

export async function getEvolucaoProducao(
  params: EvolucaoProducaoParams = {},
  signal?: AbortSignal,
): Promise<EvolucaoProducao> {
  const query = new URLSearchParams();
  if (params.produto) query.set('produto', params.produto);
  if (params.corretor_id) query.set('corretor_id', params.corretor_id);
  const qs = query.toString();
  const res = await producaoFetch(qs ? `/producao/evolucao?${qs}` : '/producao/evolucao', {
    method: 'GET',
    signal,
  });
  return (await res.json()) as EvolucaoProducao;
}

export async function listCorretorasProducao(
  params: ListCorretorasProducaoParams = {},
  signal?: AbortSignal,
): Promise<ListaCorretorasProducao> {
  const query = buildComunsQuery(params);
  if (params.ordem) query.set('ordem', params.ordem);
  const qs = query.toString();
  const res = await producaoFetch(qs ? `/producao/corretoras?${qs}` : '/producao/corretoras', {
    method: 'GET',
    signal,
  });
  return (await res.json()) as ListaCorretorasProducao;
}

export function buildCorretorasCsvPath(params: ListCorretorasProducaoParams = {}): string {
  const query = buildComunsQuery(params);
  if (params.ordem) query.set('ordem', params.ordem);
  const qs = query.toString();
  return qs ? `/producao/corretoras.csv?${qs}` : '/producao/corretoras.csv';
}

function triggerCsvDownload(blob: Blob, fallbackFilename: string, disposition: string | null): void {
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

export async function downloadCorretorasCsv(
  params: ListCorretorasProducaoParams = {},
): Promise<void> {
  const res = await producaoFetch(buildCorretorasCsvPath(params), { method: 'GET' });
  const blob = await res.blob();
  const fallback = `corretoras_${params.periodo ?? 'mes'}_${params.referencia ?? 'atual'}.csv`;
  triggerCsvDownload(blob, fallback, res.headers.get('Content-Disposition'));
}

export async function getFichaCorretoraProducao(
  corretorId: string,
  params: { referencia?: string; periodo?: PeriodoProducao } = {},
  signal?: AbortSignal,
): Promise<FichaCorretoraProducao> {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.periodo) query.set('periodo', params.periodo);
  const qs = query.toString();
  const base = `/producao/corretoras/${encodeURIComponent(corretorId)}`;
  const res = await producaoFetch(qs ? `${base}?${qs}` : base, { method: 'GET', signal });
  return (await res.json()) as FichaCorretoraProducao;
}

export async function consultarParcelasCorretora(
  corretorId: string,
  payload: ConsultaParcelasRequest,
  signal?: AbortSignal,
): Promise<ConsultaParcelasResponse> {
  const body: ConsultaParcelasRequest = {
    competencia: payload.competencia,
    pagina: payload.pagina,
  };
  const buscaLimpa = payload.busca?.trim();
  if (buscaLimpa) {
    body.busca = buscaLimpa;
  }
  const res = await producaoFetch(
    `/producao/corretoras/${encodeURIComponent(corretorId)}/parcelas/consulta`,
    {
      method: 'POST',
      body,
      signal,
    },
  );
  return (await res.json()) as ConsultaParcelasResponse;
}

export function buildComparativoQuery(params: ComparativoProducaoParams = {}): URLSearchParams {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.modo) query.set('modo', params.modo);
  if (params.produto) query.set('produto', params.produto);
  const busca = params.busca?.trim();
  if (busca) query.set('busca', busca);
  return query;
}

export async function getComparativoProducao(
  params: ComparativoProducaoParams = {},
  signal?: AbortSignal,
): Promise<ComparativoProducao> {
  const qs = buildComparativoQuery(params).toString();
  const res = await producaoFetch(qs ? `/producao/comparativo?${qs}` : '/producao/comparativo', {
    method: 'GET',
    signal,
  });
  return (await res.json()) as ComparativoProducao;
}

export function buildComparativoCsvPath(params: ComparativoProducaoParams = {}): string {
  const qs = buildComparativoQuery(params).toString();
  return qs ? `/producao/comparativo.csv?${qs}` : '/producao/comparativo.csv';
}

export async function downloadComparativoCsv(
  params: ComparativoProducaoParams = {},
): Promise<void> {
  const res = await producaoFetch(buildComparativoCsvPath(params), { method: 'GET' });
  const blob = await res.blob();
  triggerCsvDownload(blob, 'comparativo_2025_2026.csv', res.headers.get('Content-Disposition'));
}

export async function uploadImportacaoProducao(
  arquivo: File,
  referencia?: string,
  signal?: AbortSignal,
): Promise<PreviaImportacao> {
  const formData = new FormData();
  formData.append('arquivo', arquivo);
  if (referencia) {
    formData.append('referencia', referencia);
  }
  const res = await producaoFetch('/producao/importacoes', {
    method: 'POST',
    formData,
    signal,
  });
  return (await res.json()) as PreviaImportacao;
}

export async function confirmarImportacaoProducao(
  importacaoId: string,
  payload: ConfirmarImportacaoRequest,
): Promise<ImportacaoItem> {
  const res = await producaoFetch(
    `/producao/importacoes/${encodeURIComponent(importacaoId)}/confirmar`,
    {
      method: 'POST',
      body: payload,
    },
  );
  return (await res.json()) as ImportacaoItem;
}

export async function descartarImportacaoProducao(importacaoId: string): Promise<void> {
  await producaoFetch(`/producao/importacoes/${encodeURIComponent(importacaoId)}`, {
    method: 'DELETE',
  });
}

export async function listImportacoesProducao(
  params: ListImportacoesParams = {},
  signal?: AbortSignal,
): Promise<ListaImportacoes> {
  const query = new URLSearchParams();
  if (params.fonte) query.set('fonte', params.fonte);
  if (params.pagina !== undefined) query.set('pagina', String(params.pagina));
  const qs = query.toString();
  const res = await producaoFetch(qs ? `/producao/importacoes?${qs}` : '/producao/importacoes', {
    method: 'GET',
    signal,
  });
  return (await res.json()) as ListaImportacoes;
}

export async function listVinculosProducao(signal?: AbortSignal): Promise<VinculoProducao[]> {
  const res = await producaoFetch('/producao/vinculos', { method: 'GET', signal });
  return (await res.json()) as VinculoProducao[];
}

export async function salvarVinculoProducao(
  payload: SalvarVinculoRequest,
): Promise<SalvarVinculoResponse> {
  const res = await producaoFetch('/producao/vinculos', { method: 'PUT', body: payload });
  return (await res.json()) as SalvarVinculoResponse;
}

export async function reprocessarDocumentoProducao(
  documento: string,
): Promise<{ linhas_alteradas: number }> {
  const res = await producaoFetch('/producao/vinculos/reprocessar', {
    method: 'POST',
    body: { documento },
  });
  return (await res.json()) as { linhas_alteradas: number };
}

export async function listNaoVinculadosProducao(
  params: { referencia?: string; competencia_pa?: string } = {},
  signal?: AbortSignal,
): Promise<NaoVinculadoItem[]> {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.competencia_pa) query.set('competencia_pa', params.competencia_pa);
  const qs = query.toString();
  const res = await producaoFetch(
    qs ? `/producao/nao-vinculados?${qs}` : '/producao/nao-vinculados',
    { method: 'GET', signal },
  );
  return (await res.json()) as NaoVinculadoItem[];
}

export async function listRamosInternos(signal?: AbortSignal): Promise<RamoInternoItem[]> {
  const res = await producaoFetch('/producao/ramos-internos', { method: 'GET', signal });
  return (await res.json()) as RamoInternoItem[];
}

export async function salvarRamosInternos(itens: RamoInternoItem[]): Promise<RamoInternoItem[]> {
  const res = await producaoFetch('/producao/ramos-internos', {
    method: 'PUT',
    body: itens,
  });
  return (await res.json()) as RamoInternoItem[];
}
