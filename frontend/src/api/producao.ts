import { ApiError, getApiBaseUrl } from './client';
import { clearQueryCache } from './queryCache';
import type { components, operations } from './schema';

/**
 * Tipos e helpers da API de Produção Bradesco derivados diretamente de schema.d.ts
 * (gerado de backend/openapi.json via `pnpm gen:api`).
 */

type Schemas = components['schemas'];

export type FonteProducao = Schemas['ReferenciaItem']['fonte'];
export type PeriodoProducao = Schemas['VisaoGeralProducao']['periodo'];
export type ProdutoProducao = Schemas['MixProdutoItem']['produto'];
export type ProdutoRamoInterno = Schemas['RamoInternoItem']['produto'];
export type SituacaoImportacao = Schemas['ImportacaoItem']['situacao'];
export type ModoComparativo = Schemas['ComparativoProducao']['modo'];
export type StatusComparativo = NonNullable<Schemas['LinhaComparativo']['status']>;
export type EscopoProducao = Schemas['VisaoGeralProducao']['escopo'];
export type StatusLinhaCorretora = Schemas['LinhaCorretora']['status'];

export type ReferenciaItem = Schemas['ReferenciaItem'];
export type CompetenciaItem = Schemas['CompetenciaItem'];
export type ReferenciasProducao = Schemas['ReferenciasProducao'];
export type ValorComFonte = Schemas['ValorComFonte'];
export type VisaoGeralKpis = Schemas['VisaoGeralKpis'];
export type RankingCorretoraItem = Schemas['RankingCorretoraItem'];
export type MixProdutoItem = Schemas['MixProdutoItem'];
export type ParetoPonto = Schemas['ParetoPonto'];
export type ParetoDados = Schemas['ParetoDados'];
export type HeatmapLinha = Schemas['HeatmapLinha'];
export type TreemapCorretoraItem = Schemas['TreemapCorretoraItem'];
export type TreemapProdutoGrupo = Schemas['TreemapProdutoGrupo'];
export type InsightProducao = Schemas['InsightProducao'];
export type AlertaProducao = Schemas['AlertaProducao'];
export type VisaoGeralProducao = Schemas['VisaoGeralProducao'];
export type RitmoMeta = Schemas['RitmoMeta'];
export type EvolucaoPonto = Schemas['EvolucaoPonto'];
export type EvolucaoProducao = Schemas['EvolucaoProducao'];
export type LinhaCorretora = Schemas['LinhaCorretora'];
export type ListaCorretorasProducao = Schemas['ListaCorretorasProducao'];
export type FichaCorretoraKpis = Schemas['FichaCorretoraKpis'];
export type FichaProdutoLinha = Schemas['FichaProdutoLinha'];
export type FichaCorretoraProducao = Schemas['FichaCorretoraProducao'];
export type ParcelaAceita = Schemas['ParcelaAceita'];
export type ConsultaParcelasRequest = Schemas['ConsultaParcelasRequest'];
export type ConsultaParcelasResponseResumo = Schemas['ConsultaParcelasResponseResumo'];
export type ConsultaParcelasResponse = Schemas['ConsultaParcelasResponse'];
export type ComparativoKpis = Schemas['ComparativoKpis'];
export type ComparativoProdutoItem = Schemas['ComparativoProdutoItem'];
export type ComparativoVariacaoItem = Schemas['ComparativoVariacaoItem'];
export type LinhaComparativo = Schemas['LinhaComparativo'];
export type ComparativoProducaoContagens = Schemas['ComparativoProducaoContagens'];
export type ComparativoProducao = Schemas['ComparativoProducao'];
export type TotalConfereItem = Schemas['TotalConfereItem'];
export type CandidatoVinculo = Schemas['CandidatoVinculo'];
export type NaoVinculadoPrevia = Schemas['NaoVinculadoPrevia'];
export type SnapshotSubstituidoInfo = Schemas['SnapshotSubstituidoInfo'];
export type PreviaImportacaoContagens = Schemas['PreviaImportacaoContagens'];
export type PreviaImportacao = Schemas['PreviaImportacao'];
export type VinculoOcorrencia = Schemas['VinculoOcorrencia'];
export type ConfirmarImportacaoRequest = Schemas['ConfirmarImportacaoRequest'];
export type ImportacaoResumo = Schemas['ImportacaoResumo'];
export type ImportacaoItem = Schemas['ImportacaoItem'];
export type ListaImportacoes = Schemas['ListaImportacoes'];
export type VinculoProducao = Schemas['VinculoProducao'];
export type SalvarVinculoRequest = Schemas['SalvarVinculoRequest'];
export type SalvarVinculoResponse = Schemas['SalvarVinculoResponse'];
export type ReprocessarResponse = Schemas['ReprocessarResponse'];
export type NaoVinculadoItem = Schemas['NaoVinculadoItem'];
export type RamoInternoItem = Schemas['RamoInternoItem'];
export type FontesBradesco = Schemas['FontesBradesco'];
export type MesFontesBradesco = Schemas['MesFontesBradesco'];
export type ConsultaFonteBradesco = Schemas['ConsultaFonteBradesco'];
export type MapaFonteBradesco = Schemas['MapaFonteBradesco'];
export type PremioAceitoFonteBradesco = Schemas['PremioAceitoFonteBradesco'];
export type CorretoraFontesBradesco = Schemas['CorretoraFontesBradesco'];
export type SituacaoConsultaBradesco = ConsultaFonteBradesco['situacao'];
export type MotivoSemDiferencaBradesco = NonNullable<FontesBradesco['sem_diferenca_mapa']>;

export type FiltrosProducaoComuns = NonNullable<
  operations['visao_producao_visao_geral_get']['parameters']['query']
>;
export type ListCorretorasProducaoParams = NonNullable<
  operations['corretoras_producao_corretoras_get']['parameters']['query']
>;
export type FichaCorretoraProducaoParams = NonNullable<
  operations['ficha_producao_corretoras__corretor_id__get']['parameters']['query']
>;
export type ComparativoProducaoParams = NonNullable<
  operations['comparativo_producao_comparativo_get']['parameters']['query']
>;
export type EvolucaoProducaoParams = NonNullable<
  operations['evolucao_producao_evolucao_get']['parameters']['query']
>;
export type ListImportacoesParams = NonNullable<
  operations['historico_producao_importacoes_get']['parameters']['query']
>;
export type ListNaoVinculadosParams = NonNullable<
  operations['nao_vinculados_producao_nao_vinculados_get']['parameters']['query']
>;

export const HISTORICO_POR_PAGINA = 25;
export const PARCELAS_POR_PAGINA = 50;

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
    if (response.status === 401) {
      clearQueryCache();
    }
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

export function triggerDownload(blob: Blob, fallbackFilename: string, disposition: string | null): void {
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
  triggerDownload(blob, fallback, res.headers.get('Content-Disposition'));
}

export type RegioesProducao = Schemas['RegioesProducao'];
export type RegioesParams = NonNullable<
  operations['regioes_producao_regioes_get']['parameters']['query']
>;

function regioesQuery(params: RegioesParams): string {
  const query = buildComunsQuery(params);
  if (params.divisao) query.set('divisao', params.divisao);
  if (params.responsavel_id) query.set('responsavel_id', params.responsavel_id);
  return query.toString();
}

export async function getRegioesProducao(
  params: RegioesParams,
  signal?: AbortSignal,
): Promise<RegioesProducao> {
  const res = await producaoFetch(`/producao/regioes?${regioesQuery(params)}`, { signal });
  return (await res.json()) as RegioesProducao;
}

export type AberturaMapa = Schemas['AberturaMapa'];

/** Conta uma abertura do Google Maps (spec 049, regra 11). A chave só vem quando pode abrir. */
export async function abrirMapaRegioes(): Promise<AberturaMapa> {
  const res = await producaoFetch('/producao/regioes/mapa', { method: 'POST' });
  return (await res.json()) as AberturaMapa;
}

export async function downloadRegioesXlsx(params: RegioesParams): Promise<void> {
  const res = await producaoFetch(`/producao/regioes.xlsx?${regioesQuery(params)}`);
  const nome = `producao-regioes-${params.referencia ?? 'atual'}-${params.periodo ?? 'mes'}.xlsx`;
  triggerDownload(await res.blob(), nome, res.headers.get('Content-Disposition'));
}

export async function getFichaCorretoraProducao(
  corretorId: string,
  params: FichaCorretoraProducaoParams = {},
  signal?: AbortSignal,
): Promise<FichaCorretoraProducao> {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.periodo) query.set('periodo', params.periodo);
  if (params.competencia_pa) query.set('competencia_pa', params.competencia_pa);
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
  triggerDownload(blob, 'comparativo_2025_2026.csv', res.headers.get('Content-Disposition'));
}

export async function uploadImportacaoProducao(
  arquivo: File,
  referencia?: string | null,
  signal?: AbortSignal,
): Promise<PreviaImportacao> {
  const formData = new FormData();
  formData.append('arquivo', arquivo);
  const refLimpa = referencia?.trim();
  if (refLimpa) {
    formData.append('referencia', refLimpa);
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
): Promise<ReprocessarResponse> {
  const res = await producaoFetch('/producao/vinculos/reprocessar', {
    method: 'POST',
    body: { documento },
  });
  return (await res.json()) as ReprocessarResponse;
}

export async function listNaoVinculadosProducao(
  params: ListNaoVinculadosParams = {},
  signal?: AbortSignal,
): Promise<NaoVinculadoItem[]> {
  const query = new URLSearchParams();
  if (params.referencia) query.set('referencia', params.referencia);
  if (params.competencia_pa) query.set('competencia_pa', params.competencia_pa);
  const busca = params.busca?.trim();
  if (busca) query.set('busca', busca);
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

export async function getFontesBradesco(
  mes?: string,
  signal?: AbortSignal,
): Promise<FontesBradesco> {
  const qs = mes ? `?mes=${encodeURIComponent(mes)}` : '';
  const res = await producaoFetch(`/producao/bradesco/fontes${qs}`, {
    method: 'GET',
    signal,
  });
  return (await res.json()) as FontesBradesco;
}
