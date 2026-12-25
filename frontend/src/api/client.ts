import type { Desafio } from '../auth/SegundoFator';
import { clearQueryCache } from './queryCache';
import type { components } from './schema';
import type {
  AceitarConviteRequest,
  AtualizarUsuarioRequest,
  ConvitePreviewResponse,
  Corretor,
  CorretorCriar,
  CorretorEditar,
  CriarConviteCorretorRequest,
  CriarConviteRequest,
  CriarConviteResponse,
  DadosBancarios,
  DadosBancariosIn,
  EtapaCorretor,
  Interacao,
  InteracaoIn,
  LinkConviteResponse,
  LoginRequest,
  PaginaCorretores,
  PaginaInteracoes,
  ResponsavelOut,
  TrocarSenhaRequest,
  UsuarioItem,
  UsuarioSessao,
} from './types';

// tipos gerados de backend/openapi.json (pnpm gen:api)
export type HealthResponse = components['schemas']['HealthOut'];

const DEFAULT_API_BASE_URL = 'http://localhost:8000';
const SAFE_HTTP_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_URL?.trim();
  const base = configured && configured.length > 0 ? configured : DEFAULT_API_BASE_URL;
  return base.replace(/\/+$/, '');
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string | undefined;
  readonly retryAfter: number | undefined;
  /** Nome do campo inválido num 422 (nunca o valor enviado). */
  readonly campo: string | undefined;
  /** Domínio de e-mail permitido devolvido num erro de domínio. */
  readonly dominio: string | undefined;
  /** Rótulos do que falta num disparo recusado (`falta_dado`). */
  readonly faltas: string[] | undefined;

  constructor(
    status: number,
    message: string,
    options?: { detail?: string; retryAfter?: number; campo?: string; dominio?: string; faltas?: string[] },
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = options?.detail;
    this.retryAfter = options?.retryAfter;
    this.campo = options?.campo;
    this.dominio = options?.dominio;
    this.faltas = options?.faltas;
  }
}

/** Campo do 422: `detail.campo` (rotas de cadastro) ou o último nome em `detail[0].loc`; campo de
 * item de lista sai com o caminho (`socios.1.cpf`), para a tela achar a linha. */
function campoDoErro(parsed: unknown): string | undefined {
  if (typeof parsed !== 'object' || parsed === null || !('detail' in parsed)) {
    return undefined;
  }
  const detail = (parsed as { detail: unknown }).detail;
  if (typeof detail === 'object' && detail !== null && !Array.isArray(detail)) {
    const campo = (detail as { campo?: unknown }).campo;
    return typeof campo === 'string' ? campo : undefined;
  }
  if (Array.isArray(detail) && typeof detail[0] === 'object' && detail[0] !== null) {
    const loc = (detail[0] as { loc?: unknown }).loc;
    if (Array.isArray(loc)) {
      if (typeof loc[2] === 'number' && typeof loc[3] === 'string') return loc.slice(1).join('.');
      const nomes = loc.filter((parte): parte is string => typeof parte === 'string');
      return nomes.length > 1 ? nomes[nomes.length - 1] : undefined;
    }
  }
  return undefined;
}

/** Domínio retornado em `detail.dominio` quando `detail` é objeto. */
function dominioDoErro(parsed: unknown): string | undefined {
  if (typeof parsed !== 'object' || parsed === null || !('detail' in parsed)) {
    return undefined;
  }
  const detail = (parsed as { detail: unknown }).detail;
  if (typeof detail === 'object' && detail !== null && !Array.isArray(detail)) {
    const dominio = (detail as { dominio?: unknown }).dominio;
    return typeof dominio === 'string' ? dominio : undefined;
  }
  return undefined;
}

function faltasDoErro(parsed: unknown): string[] | undefined {
  const faltas = (parsed as { faltas?: unknown } | null | undefined)?.faltas;
  if (!Array.isArray(faltas)) return undefined;
  return faltas.flatMap((f: { rotulo?: unknown } | null) => (typeof f?.rotulo === 'string' ? [f.rotulo] : []));
}

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) {
    return undefined;
  }
  const trimmed = headerValue.trim();
  if (/^\d+$/.test(trimmed)) {
    return Number.parseInt(trimmed, 10);
  }
  const parsedDate = Date.parse(trimmed);
  if (!Number.isNaN(parsedDate)) {
    return Math.max(0, Math.ceil((parsedDate - Date.now()) / 1000));
  }
  return undefined;
}

async function parseErrorBody(response: Response): Promise<unknown> {
  try {
    const text = await response.text();
    return text ? (JSON.parse(text) as unknown) : undefined;
  } catch {
    return undefined;
  }
}

function parseErrorDetail(parsed: unknown): string | undefined {
  if (typeof parsed === 'object' && parsed !== null && 'detail' in parsed) {
    const detail = (parsed as { detail: unknown }).detail;
    if (typeof detail === 'string') {
      return detail;
    }
    if (typeof detail === 'object' && detail !== null && !Array.isArray(detail)) {
      if ('codigo' in detail && typeof (detail as { codigo: unknown }).codigo === 'string') {
        return (detail as { codigo: string }).codigo;
      }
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
  if (typeof parsed === 'object' && parsed !== null && 'codigo' in parsed) {
    const codigo = (parsed as { codigo: unknown }).codigo;
    if (typeof codigo === 'string') {
      return codigo;
    }
  }
  return undefined;
}

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
}

export async function apiFetch(path: string, options: ApiRequestOptions = {}): Promise<Response> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = {};

  if (!SAFE_HTTP_METHODS.has(method)) {
    headers['X-Requested-With'] = 'crm';
  }

  let body: BodyInit | undefined;
  if (options.body instanceof FormData) {
    body = options.body; // o navegador define o multipart com boundary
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
    const corpo = await parseErrorBody(response);
    const detail = parseErrorDetail(corpo);
    const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));
    throw new ApiError(response.status, detail ?? `Erro HTTP ${response.status}`, {
      detail,
      retryAfter,
      campo: response.status === 422 ? campoDoErro(corpo) : undefined,
      dominio: dominioDoErro(corpo),
      faltas: faltasDoErro(corpo),
    });
  }

  return response;
}

async function parseJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T;
}

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await apiFetch('/health', { method: 'GET', signal });
  const data: unknown = await response.json();

  if (
    typeof data !== 'object' ||
    data === null ||
    !('status' in data) ||
    typeof data.status !== 'string'
  ) {
    throw new Error('Resposta inválida do endpoint /health');
  }

  return { status: data.status };
}

export async function login(payload: LoginRequest): Promise<Desafio> {
  const response = await apiFetch('/auth/login', { method: 'POST', body: payload });
  return parseJson<Desafio>(response);
}

export async function logout(): Promise<void> {
  await apiFetch('/auth/logout', { method: 'POST' });
}

export async function trocarSenha(payload: TrocarSenhaRequest): Promise<void> {
  await apiFetch('/auth/senha', { method: 'POST', body: payload });
}

export async function getMe(signal?: AbortSignal): Promise<UsuarioSessao> {
  const response = await apiFetch('/auth/me', { method: 'GET', signal });
  return parseJson<UsuarioSessao>(response);
}

export async function previewConvite(
  token: string,
  signal?: AbortSignal,
): Promise<ConvitePreviewResponse> {
  const response = await apiFetch('/auth/convites/preview', {
    method: 'POST',
    body: { token },
    signal,
  });
  return parseJson<ConvitePreviewResponse>(response);
}

export async function aceitarConvite(payload: AceitarConviteRequest): Promise<Desafio> {
  const response = await apiFetch('/auth/convites/aceitar', {
    method: 'POST',
    body: payload,
  });
  return parseJson<Desafio>(response);
}

export async function listUsuarios(signal?: AbortSignal): Promise<UsuarioItem[]> {
  const response = await apiFetch('/usuarios', { method: 'GET', signal });
  return parseJson<UsuarioItem[]>(response);
}

export async function criarConvite(payload: CriarConviteRequest): Promise<CriarConviteResponse> {
  const response = await apiFetch('/usuarios/convites', {
    method: 'POST',
    body: payload,
  });
  return parseJson<CriarConviteResponse>(response);
}

export async function criarConviteCorretor(
  payload: CriarConviteCorretorRequest,
): Promise<CriarConviteResponse> {
  const response = await apiFetch('/usuarios/convites-corretor', {
    method: 'POST',
    body: payload,
  });
  return parseJson<CriarConviteResponse>(response);
}

export async function reemitirConvite(usuarioId: string): Promise<LinkConviteResponse> {
  const response = await apiFetch(`/usuarios/${encodeURIComponent(usuarioId)}/convite`, {
    method: 'POST',
  });
  return parseJson<LinkConviteResponse>(response);
}

export async function redefinirAcesso(usuarioId: string): Promise<LinkConviteResponse> {
  const response = await apiFetch(`/usuarios/${encodeURIComponent(usuarioId)}/redefinir-acesso`, {
    method: 'POST',
  });
  return parseJson<LinkConviteResponse>(response);
}

export async function atualizarUsuario(
  usuarioId: string,
  payload: AtualizarUsuarioRequest,
): Promise<UsuarioItem | null> {
  const response = await apiFetch(`/usuarios/${encodeURIComponent(usuarioId)}`, {
    method: 'PATCH',
    body: payload,
  });

  if (response.status === 204) {
    return null;
  }

  const text = await response.text();
  if (!text) {
    return null;
  }

  return JSON.parse(text) as UsuarioItem;
}

export async function listResponsaveis(signal?: AbortSignal): Promise<ResponsavelOut[]> {
  const response = await apiFetch('/usuarios/responsaveis', { method: 'GET', signal });
  return parseJson<ResponsavelOut[]>(response);
}

export interface ListCorretoresParams {
  busca?: string;
  etapas?: EtapaCorretor[];
  responsavelId?: string;
  pagina?: number;
  porPagina?: number;
}

export async function listCorretores(
  params: ListCorretoresParams = {},
  signal?: AbortSignal,
): Promise<PaginaCorretores> {
  const query = new URLSearchParams();
  const busca = params.busca?.trim();
  if (busca) {
    query.set('busca', busca);
  }
  if (params.etapas && params.etapas.length > 0) {
    for (const etapa of params.etapas) {
      query.append('etapa', etapa);
    }
  }
  if (params.responsavelId) {
    query.set('responsavel_id', params.responsavelId);
  }
  if (params.pagina !== undefined) {
    query.set('pagina', String(params.pagina));
  }
  if (params.porPagina !== undefined) {
    query.set('por_pagina', String(params.porPagina));
  }

  const qs = query.toString();
  const response = await apiFetch(qs ? `/corretores?${qs}` : '/corretores', {
    method: 'GET',
    signal,
  });
  return parseJson<PaginaCorretores>(response);
}

export async function criarCorretor(payload: CorretorCriar): Promise<Corretor> {
  const response = await apiFetch('/corretores', {
    method: 'POST',
    body: payload,
  });
  return parseJson<Corretor>(response);
}

export async function getCorretor(corretorId: string, signal?: AbortSignal): Promise<Corretor> {
  const response = await apiFetch(`/corretores/${encodeURIComponent(corretorId)}`, {
    method: 'GET',
    signal,
  });
  return parseJson<Corretor>(response);
}

export async function editarCorretor(
  corretorId: string,
  payload: CorretorEditar,
): Promise<Corretor> {
  const response = await apiFetch(`/corretores/${encodeURIComponent(corretorId)}`, {
    method: 'PATCH',
    body: payload,
  });
  return parseJson<Corretor>(response);
}

export async function trocarResponsavel(
  corretorId: string,
  responsavelId: string,
): Promise<Corretor> {
  const response = await apiFetch(`/corretores/${encodeURIComponent(corretorId)}/responsavel`, {
    method: 'PUT',
    body: { responsavel_id: responsavelId },
  });
  return parseJson<Corretor>(response);
}

export async function getDadosBancarios(
  corretorId: string,
  signal?: AbortSignal,
): Promise<DadosBancarios | null> {
  const response = await apiFetch(
    `/corretores/${encodeURIComponent(corretorId)}/dados-bancarios`,
    {
      method: 'GET',
      signal,
    },
  );
  if (response.status === 204) {
    return null;
  }
  const text = await response.text();
  if (!text) {
    return null;
  }
  return JSON.parse(text) as DadosBancarios | null;
}

export async function gravarDadosBancarios(
  corretorId: string,
  payload: DadosBancariosIn,
): Promise<DadosBancarios> {
  const response = await apiFetch(
    `/corretores/${encodeURIComponent(corretorId)}/dados-bancarios`,
    {
      method: 'PUT',
      body: payload,
    },
  );
  return parseJson<DadosBancarios>(response);
}

export async function listInteracoes(
  corretorId: string,
  params: { pagina?: number; porPagina?: number } = {},
  signal?: AbortSignal,
): Promise<PaginaInteracoes> {
  const query = new URLSearchParams();
  if (params.pagina !== undefined) {
    query.set('pagina', String(params.pagina));
  }
  if (params.porPagina !== undefined) {
    query.set('por_pagina', String(params.porPagina));
  }
  const qs = query.toString();
  const basePath = `/corretores/${encodeURIComponent(corretorId)}/interacoes`;
  const response = await apiFetch(qs ? `${basePath}?${qs}` : basePath, {
    method: 'GET',
    signal,
  });
  return parseJson<PaginaInteracoes>(response);
}

export async function registrarInteracao(
  corretorId: string,
  payload: InteracaoIn,
): Promise<Interacao> {
  const response = await apiFetch(`/corretores/${encodeURIComponent(corretorId)}/interacoes`, {
    method: 'POST',
    body: payload,
  });
  return parseJson<Interacao>(response);
}
