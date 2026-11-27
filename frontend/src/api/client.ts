import type { components } from './schema';
import type {
  AceitarConviteRequest,
  AtualizarUsuarioRequest,
  ConvitePreviewResponse,
  CriarConviteRequest,
  CriarConviteResponse,
  LinkConviteResponse,
  LoginRequest,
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

  constructor(
    status: number,
    message: string,
    options?: { detail?: string; retryAfter?: number },
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = options?.detail;
    this.retryAfter = options?.retryAfter;
  }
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

async function parseErrorDetail(response: Response): Promise<string | undefined> {
  try {
    const text = await response.text();
    if (!text) {
      return undefined;
    }
    const parsed: unknown = JSON.parse(text);
    if (typeof parsed === 'object' && parsed !== null && 'detail' in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === 'string') {
        return detail;
      }
    }
  } catch {
    return undefined;
  }
  return undefined;
}

interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
}

async function apiFetch(path: string, options: ApiRequestOptions = {}): Promise<Response> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = {};

  if (!SAFE_HTTP_METHODS.has(method)) {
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
    const detail = await parseErrorDetail(response);
    const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));
    throw new ApiError(response.status, detail ?? `Erro HTTP ${response.status}`, {
      detail,
      retryAfter,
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

export async function login(payload: LoginRequest): Promise<void> {
  await apiFetch('/auth/login', { method: 'POST', body: payload });
}

export async function logout(): Promise<void> {
  await apiFetch('/auth/logout', { method: 'POST' });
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

export async function aceitarConvite(payload: AceitarConviteRequest): Promise<void> {
  await apiFetch('/auth/convites/aceitar', {
    method: 'POST',
    body: payload,
  });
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
