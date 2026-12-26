import { apiFetch } from './client';
import type { components, paths } from './schema';

type Schemas = components['schemas'];
export type RankingJustos = Schemas['RankingJustos'];
export type NaoVinculadasJustos = Schemas['NaoVinculadasJustos'];
export type MesCorretoraJustos = Schemas['MesCorretoraJustos'];
export type ValoresApolicesJustos = Schemas['ValoresApolicesJustos'];
export type CotacoesJustos = Schemas['CotacoesJustos'];
export type FiltrosJustos = paths['/justos/corretoras']['get']['parameters']['query'];

export async function lerRankingJustos(filtros: FiltrosJustos, signal: AbortSignal): Promise<RankingJustos> {
  const resposta = await apiFetch(`/justos/corretoras?${new URLSearchParams(filtros)}`, { signal });
  return await resposta.json() as RankingJustos;
}

export const lerRankingJustosDoMes = (competencia: string, signal: AbortSignal): Promise<RankingJustos> =>
  lerRankingJustos({ competencia, periodo: 'mes' }, signal);

export async function lerNaoVinculadasJustos(filtros: FiltrosJustos, signal: AbortSignal): Promise<NaoVinculadasJustos> {
  const resposta = await apiFetch(`/justos/corretoras/nao-vinculadas?${new URLSearchParams(filtros)}`, { signal });
  return await resposta.json() as NaoVinculadasJustos;
}

export async function lerMesesCorretoraJustos(
  corretorId: string, competencia: string, signal: AbortSignal,
): Promise<MesCorretoraJustos[]> {
  const query = new URLSearchParams({ competencia });
  const resposta = await apiFetch(`/justos/corretoras/${encodeURIComponent(corretorId)}/meses?${query}`, { signal });
  return await resposta.json() as MesCorretoraJustos[];
}

export async function lerCotacoesJustos(competencia: string, signal: AbortSignal): Promise<CotacoesJustos> {
  const resposta = await apiFetch(`/justos/cotacoes?${new URLSearchParams({ competencia })}`, { signal });
  return await resposta.json() as CotacoesJustos;
}
