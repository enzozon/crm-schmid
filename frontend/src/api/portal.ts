import { ApiError, apiFetch } from './client';
import { clearQueryCache, getCachedQuery, setCachedQuery } from './queryCache';
import type { components, paths } from './schema';

/**
 * Contrato e helpers da API do Portal do Corretor (spec 010 — #44),
 * derivados diretamente de schema.d.ts (gerado de backend/openapi.json).
 */

type Schemas = components['schemas'];

export type PortalPeriodo = Schemas['ProducaoPortal']['periodo'];
export type PortalProduto = NonNullable<
  paths['/portal/evolucao']['get']['parameters']['query']['produto']
>;
export type PortalModoComparativo = Schemas['ComparativoPortal']['modo'];

export const PORTAL_PARCELAS_POR_PAGINA = 50;
export const PORTAL_PARCELAS_MAX_PAGINA = 200;
export const PORTAL_BUSCA_MIN = 3;
export const PORTAL_BUSCA_MAX = 60;
export const PORTAL_LIMITE_PILOTO_CORRETORES = 5;

export type PortalTermo = Schemas['TermoOut'];
export type PortalAceiteTermoRequest = Schemas['AceiteTermoIn'];
export type PortalReferenciaItem = Schemas['RefPortal'];
export type PortalCompetenciaItem = Schemas['CompetenciaPortal'];
export type PortalSeguradoraReferencias = Schemas['SeguradoraReferencias'];
export type PortalReferencias = Schemas['ReferenciasPortal'];
export type PortalCorretor = Schemas['CorretorPortal'];
export type PortalProducaoKpiProduto = Schemas['KpiProdutoPortal'];
export type PortalProducao = Schemas['ProducaoPortal'];
export type PortalEvolucaoPonto = Schemas['EvolucaoPontoPortal'];
export type PortalEvolucao = Schemas['EvolucaoPortal'];
export type PortalComparativo = Schemas['ComparativoPortal'];
export type PortalParcela = Schemas['ParcelaPortal'];
export type PortalParcelasRequest = Schemas['ConsultaParcelasPortalIn'];
export type PortalParcelasResponse = Schemas['ConsultaParcelasPortalOut'];

export type PortalProducaoParams = paths['/portal/producao']['get']['parameters']['query'];
export type PortalEvolucaoParams = paths['/portal/evolucao']['get']['parameters']['query'];
export type PortalComparativoParams = paths['/portal/comparativo']['get']['parameters']['query'];

export interface PortalFetchOptions {
  signal?: AbortSignal;
  bypassCache?: boolean;
}

const SEGURADORA_LABELS: Record<string, string> = {
  bradesco: 'Bradesco Seguros',
};

export function formatarSeguradora(codigo: string): string {
  const lower = codigo.trim().toLowerCase();
  if (SEGURADORA_LABELS[lower]) {
    return SEGURADORA_LABELS[lower];
  }
  if (!codigo) {
    return 'Seguradora';
  }
  return codigo.charAt(0).toUpperCase() + codigo.slice(1);
}

/**
 * Converte campos numéricos serializados como string pelo Pydantic (Decimal) para number.
 */
export function parsePortalDecimal(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined) {
    return null;
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null;
  }
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

export function isTermoPendenteError(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 403) {
    return false;
  }
  const detail = (error.detail ?? error.message ?? '').toLowerCase();
  return detail === 'termo_pendente' || detail.includes('termo_pendente');
}

export function formatPortalRateLimitError(error: ApiError): string {
  if (error.retryAfter !== undefined && error.retryAfter > 0) {
    const segundos = error.retryAfter;
    if (segundos >= 60) {
      const minutos = Math.ceil(segundos / 60);
      return `Limite de consultas atingido. Aguarde ${minutos} ${minutos === 1 ? 'minuto' : 'minutos'} e tente novamente.`;
    }
    return `Limite de consultas atingido. Aguarde ${segundos} ${segundos === 1 ? 'segundo' : 'segundos'} e tente novamente.`;
  }
  return 'Limite de consultas atingido. Aguarde um instante e tente novamente.';
}

async function cachedPortalGet<T>(
  cacheKey: string,
  path: string,
  options: PortalFetchOptions = {},
): Promise<T> {
  if (!options.bypassCache) {
    const cached = getCachedQuery<T>(cacheKey);
    if (cached !== undefined) {
      return cached;
    }
  }

  const res = await apiFetch(path, { method: 'GET', signal: options.signal });
  const data = (await res.json()) as T;
  setCachedQuery(cacheKey, data);
  return data;
}

export async function getPortalTermo(signal?: AbortSignal): Promise<PortalTermo> {
  const res = await apiFetch('/portal/termo', { method: 'GET', signal });
  return (await res.json()) as PortalTermo;
}

export async function aceitarPortalTermo(versao: string): Promise<void> {
  const body: PortalAceiteTermoRequest = { versao };
  await apiFetch('/portal/termo/aceite', {
    method: 'POST',
    body,
  });
  clearQueryCache();
}

export async function getPortalReferencias(
  options: PortalFetchOptions = {},
): Promise<PortalReferencias> {
  return cachedPortalGet<PortalReferencias>('portal:referencias', '/portal/referencias', options);
}

export async function getPortalProducao(
  params: PortalProducaoParams,
  options: PortalFetchOptions = {},
): Promise<PortalProducao> {
  const query = new URLSearchParams();
  query.set('seguradora', params.seguradora);
  if (params.referencia) {
    query.set('referencia', params.referencia);
  }
  if (params.periodo) {
    query.set('periodo', params.periodo);
  }
  const qs = query.toString();
  return cachedPortalGet<PortalProducao>(
    `portal:producao:${qs}`,
    `/portal/producao?${qs}`,
    options,
  );
}

export async function getPortalEvolucao(
  params: PortalEvolucaoParams,
  options: PortalFetchOptions = {},
): Promise<PortalEvolucao> {
  const query = new URLSearchParams();
  query.set('seguradora', params.seguradora);
  if (params.produto) {
    query.set('produto', params.produto);
  }
  const qs = query.toString();
  return cachedPortalGet<PortalEvolucao>(
    `portal:evolucao:${qs}`,
    `/portal/evolucao?${qs}`,
    options,
  );
}

export async function getPortalComparativo(
  params: PortalComparativoParams,
  options: PortalFetchOptions = {},
): Promise<PortalComparativo> {
  const query = new URLSearchParams();
  query.set('seguradora', params.seguradora);
  query.set('referencia', params.referencia);
  if (params.modo) {
    query.set('modo', params.modo);
  }
  if (params.produto) {
    query.set('produto', params.produto);
  }
  const qs = query.toString();
  return cachedPortalGet<PortalComparativo>(
    `portal:comparativo:${qs}`,
    `/portal/comparativo?${qs}`,
    options,
  );
}

export async function consultarPortalParcelas(
  payload: PortalParcelasRequest,
  options: PortalFetchOptions = {},
): Promise<PortalParcelasResponse> {
  const buscaLimpa = payload.busca?.trim();
  const body: PortalParcelasRequest = {
    seguradora: payload.seguradora,
    competencia: payload.competencia,
    pagina: Math.min(PORTAL_PARCELAS_MAX_PAGINA, Math.max(1, payload.pagina)),
  };
  if (buscaLimpa) {
    body.busca = buscaLimpa;
  }

  const cacheKey = `portal:parcelas:${JSON.stringify(body)}`;
  if (!options.bypassCache) {
    const cached = getCachedQuery<PortalParcelasResponse>(cacheKey);
    if (cached !== undefined) {
      return cached;
    }
  }

  const res = await apiFetch('/portal/parcelas/consulta', {
    method: 'POST',
    body,
    signal: options.signal,
  });
  const data = (await res.json()) as PortalParcelasResponse;
  setCachedQuery(cacheKey, data);
  return data;
}
