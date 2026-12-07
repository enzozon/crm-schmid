import { ApiError, apiFetch, getApiBaseUrl } from '../../api/client';
import { clearQueryCache } from '../../api/queryCache';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];

export type ColetaBradesco = Schemas['ColetaBradesco'];
export type SituacaoColeta = ColetaBradesco['situacao'];
export type ResumoFonteColeta = Schemas['ResumoFonteColeta'];
export type SituacaoResumoFonte = ResumoFonteColeta['situacao'];

export interface PedidoColetaResultado {
  coleta: ColetaBradesco;
  jaExistia: boolean;
}

async function parseErrorDetail(response: Response): Promise<string | undefined> {
  try {
    const text = await response.text();
    if (!text) return undefined;
    const parsed: unknown = JSON.parse(text);
    if (typeof parsed === 'object' && parsed !== null && 'detail' in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === 'string') return detail;
    }
  } catch {
    return undefined;
  }
  return undefined;
}

function isColetaBradesco(value: unknown): value is ColetaBradesco {
  return (
    typeof value === 'object' &&
    value !== null &&
    'id' in value &&
    typeof (value as { id: unknown }).id === 'string' &&
    'situacao' in value &&
    typeof (value as { situacao: unknown }).situacao === 'string'
  );
}

export async function getUltimaColetaBradesco(
  signal?: AbortSignal,
): Promise<ColetaBradesco | null> {
  const response = await apiFetch('/producao/coletas/ultima', { method: 'GET', signal });
  if (response.status === 204) {
    return null;
  }
  const text = await response.text();
  if (!text) {
    return null;
  }
  const parsed: unknown = JSON.parse(text);
  if (parsed === null) {
    return null;
  }
  return parsed as ColetaBradesco;
}

export async function pedirColetaBradesco(signal?: AbortSignal): Promise<PedidoColetaResultado> {
  const response = await fetch(`${getApiBaseUrl()}/producao/coletas`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-Requested-With': 'crm' },
    signal,
  });

  if (response.status === 409) {
    let parsed: unknown;
    try {
      parsed = (await response.json()) as unknown;
    } catch {
      parsed = null;
    }
    if (isColetaBradesco(parsed)) {
      return { coleta: parsed, jaExistia: true };
    }
    const ultima = await getUltimaColetaBradesco(signal);
    if (ultima) {
      return { coleta: ultima, jaExistia: true };
    }
    throw new ApiError(409, 'Já existe uma coleta em andamento.');
  }

  if (!response.ok) {
    if (response.status === 401) {
      clearQueryCache();
    }
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail ?? `Erro HTTP ${response.status}`, { detail });
  }

  const coleta = (await response.json()) as ColetaBradesco;
  return { coleta, jaExistia: false };
}
