import { ApiError, getApiBaseUrl } from './client';
import { clearQueryCache, getCachedQuery, setCachedQuery } from './queryCache';

/**
 * Contrato local da API do Portal do Corretor (spec 010 — #44).
 * Será substituído pelos tipos gerados em schema.d.ts quando o backend for mesclado.
 */

export type PortalPeriodo = 'mes' | 'ano';
export type PortalProduto = 'auto' | 'residencial' | 'demais_re';
export type PortalModoComparativo = 'proporcional' | 'ano_cheio';

export const PORTAL_PARCELAS_POR_PAGINA = 50;
export const PORTAL_PARCELAS_MAX_PAGINA = 200;
export const PORTAL_BUSCA_MIN = 3;
export const PORTAL_BUSCA_MAX = 60;
export const PORTAL_LIMITE_PILOTO_CORRETORES = 5;

export interface PortalTermo {
  versao: string;
  texto: string;
  aceito: boolean;
}

export interface PortalReferenciaItem {
  referencia: string;
  fonte?: string;
  importado_em?: string;
}

export interface PortalCompetenciaItem {
  competencia: string;
  importado_em?: string;
}

export interface PortalSeguradoraReferencias {
  codigo: string;
  nome?: string;
  mapa: PortalReferenciaItem[];
  premio: PortalCompetenciaItem[];
}

export interface PortalReferencias {
  seguradoras: PortalSeguradoraReferencias[];
}

export interface PortalProducaoKpiProduto {
  produto: PortalProduto;
  realizado: number | null;
  itens?: number | null;
  pct_real_obj?: number | null;
  sparkline?: number[];
}

export interface PortalProducao {
  seguradora?: string;
  referencia?: string | null;
  periodo?: PortalPeriodo;
  corretor: {
    nome: string;
  };
  total?: number | null;
  itens_total?: number | null;
  pct_real_obj?: number | null;
  premio_aceito_atual?: number | null;
  competencia_pa_atual?: string | null;
  premio_aceito_acumulado?: number | null;
  sparkline?: number[];
  kpis: PortalProducaoKpiProduto[];
}

export interface PortalEvolucaoPonto {
  competencia: string;
  valor?: number | null;
  auto?: number | null;
  re?: number | null;
  residencial?: number | null;
  demais_re?: number | null;
}

export interface PortalEvolucao {
  serie: PortalEvolucaoPonto[];
}

export interface PortalComparativoProduto {
  produto: PortalProduto;
  valor_atual: number | null;
  valor_base: number | null;
  diferenca: number | null;
  variacao_pct: number | null;
  base_estimada?: boolean;
}

export interface PortalComparativo {
  seguradora?: string;
  referencia: string | null;
  modo: PortalModoComparativo;
  ano_atual: number;
  ano_anterior: number;
  valor_atual: number | null;
  valor_base: number | null;
  valor_anterior_cheio?: number | null;
  diferenca: number | null;
  variacao_pct: number | null;
  itens_atual?: number | null;
  itens_base?: number | null;
  base_estimada: boolean;
  base_indisponivel?: boolean;
  permite_ano_cheio?: boolean;
  nota_metodo?: string | null;
  por_produto?: PortalComparativoProduto[];
}

export interface PortalParcela {
  apolice: string | null;
  parcela: string | null;
  produto: string | null;
  premio: number;
  segurado: string | null;
}

export interface PortalParcelasRequest {
  seguradora: string;
  competencia: string;
  busca?: string;
  pagina: number;
}

export interface PortalParcelasResponse {
  itens: PortalParcela[];
  total: number;
  pagina?: number;
  por_pagina?: number;
}

export interface PortalProducaoParams {
  seguradora: string;
  referencia?: string;
  periodo: PortalPeriodo;
}

export interface PortalEvolucaoParams {
  seguradora: string;
  produto?: PortalProduto;
}

export interface PortalComparativoParams {
  seguradora: string;
  referencia?: string;
  modo: PortalModoComparativo;
  produto?: PortalProduto;
}

export interface PortalFetchOptions {
  signal?: AbortSignal;
  bypassCache?: boolean;
}

const SEGURADORA_LABELS: Record<string, string> = {
  bradesco: 'Bradesco Seguros',
};

export function formatarSeguradora(codigo: string, nome?: string): string {
  if (nome && nome.trim().length > 0) {
    return nome.trim();
  }
  const lower = codigo.trim().toLowerCase();
  if (SEGURADORA_LABELS[lower]) {
    return SEGURADORA_LABELS[lower];
  }
  if (!codigo) {
    return 'Seguradora';
  }
  return codigo.charAt(0).toUpperCase() + codigo.slice(1);
}

export function isTermoPendenteError(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 403) {
    return false;
  }
  const detail = (error.detail ?? error.message ?? '').toLowerCase();
  return detail === 'termo_pendente' || detail.includes('termo_pendente');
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
      if (typeof detail === 'object' && detail !== null) {
        if ('code' in detail && typeof (detail as { code: unknown }).code === 'string') {
          return (detail as { code: string }).code;
        }
        if ('message' in detail && typeof (detail as { message: unknown }).message === 'string') {
          return (detail as { message: string }).message;
        }
      }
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

async function portalFetch(
  path: string,
  options: {
    method?: 'GET' | 'POST';
    body?: unknown;
    signal?: AbortSignal;
  } = {},
): Promise<Response> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = {};

  if (!SAFE_METHODS.has(method)) {
    headers['X-Requested-With'] = 'crm';
  }

  let body: string | undefined;
  if (options.body !== undefined) {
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

  const res = await portalFetch(path, { method: 'GET', signal: options.signal });
  const data = (await res.json()) as T;
  setCachedQuery(cacheKey, data);
  return data;
}

export async function getPortalTermo(signal?: AbortSignal): Promise<PortalTermo> {
  const res = await portalFetch('/portal/termo', { method: 'GET', signal });
  return (await res.json()) as PortalTermo;
}

export async function aceitarPortalTermo(versao: string): Promise<void> {
  await portalFetch('/portal/termo/aceite', {
    method: 'POST',
    body: { versao },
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
  query.set('periodo', params.periodo);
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
  if (params.referencia) {
    query.set('referencia', params.referencia);
  }
  query.set('modo', params.modo);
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

  const res = await portalFetch('/portal/parcelas/consulta', {
    method: 'POST',
    body,
    signal: options.signal,
  });
  const data = (await res.json()) as PortalParcelasResponse;
  setCachedQuery(cacheKey, data);
  return data;
}
