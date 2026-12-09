import { apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];

export type Alerta = Schemas['AlertaComercial'];
export type ListaAlertas = Schemas['ListaAlertas'];
export type ResumoAlertas = Schemas['ResumoAlertas'];
export type Limiar = Schemas['Limiar'];
export type AlterarLimiar = Schemas['AlterarLimiar'];
export type TipoAlerta = Alerta['tipo'];
export type SituacaoAlerta = Alerta['situacao'];
export type UrgenciaAlerta = Alerta['urgencia'];
export type AcaoAlerta = NonNullable<Alerta['acao']>;
export type MotivoDescarte = NonNullable<Alerta['motivo']>;

export const POR_PAGINA = 50;

export interface FiltrosAlertas {
  situacao?: SituacaoAlerta;
  tipo?: TipoAlerta;
  urgencia?: UrgenciaAlerta;
  /** Primeiro dia do mês (AAAA-MM-01). */
  competencia?: string;
  responsavel_id?: string;
  pagina: number;
}

function parametros(filtros: Record<string, unknown>): URLSearchParams {
  const params = new URLSearchParams();
  for (const [chave, valor] of Object.entries(filtros)) {
    if (valor !== undefined && valor !== '') params.set(chave, String(valor));
  }
  return params;
}

export async function listarAlertas(filtros: FiltrosAlertas, signal?: AbortSignal): Promise<ListaAlertas> {
  const { pagina, ...resto } = filtros;
  const query = parametros({ ...resto, limite: POR_PAGINA, offset: (pagina - 1) * POR_PAGINA });
  const response = await apiFetch(`/alertas?${query}`, { signal });
  return (await response.json()) as ListaAlertas;
}

export async function lerResumoAlertas(signal?: AbortSignal): Promise<ResumoAlertas> {
  const response = await apiFetch('/alertas/resumo', { signal });
  return (await response.json()) as ResumoAlertas;
}

export type AlterarSituacao = Schemas['AlterarSituacao'];

export async function alterarSituacao(id: string, corpo: AlterarSituacao): Promise<Alerta> {
  const response = await apiFetch(`/alertas/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: corpo,
  });
  return (await response.json()) as Alerta;
}

export async function listarLimiares(signal?: AbortSignal): Promise<Limiar[]> {
  const response = await apiFetch('/alertas/limiares', { signal });
  return (await response.json()) as Limiar[];
}

export async function alterarLimiar(tipo: TipoAlerta, corpo: AlterarLimiar): Promise<Limiar> {
  const response = await apiFetch(`/alertas/limiares/${tipo}`, {
    method: 'PUT',
    body: corpo,
  });
  return (await response.json()) as Limiar;
}
