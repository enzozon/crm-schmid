import { useEffect, useState } from 'react';
import { apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];

export type Cartao = Schemas['Cartao'];
export type ErroRobo = Schemas['ErroRobo'];
export type DetalheErro = Schemas['DetalheErro'];
export type Orientacao = Schemas['Orientacao'];
export type SeletorProposto = Schemas['SeletorProposto'];
export type NomeRobo = Cartao['robo'];
export type TipoErro = ErroRobo['tipo'];
export type Catalogo = Record<string, Orientacao>;

export interface FiltrosErros {
  robo?: NomeRobo;
  tipo?: TipoErro;
  dias: 7 | 30;
  cursor?: string;
}

export async function listarRobos(signal?: AbortSignal): Promise<Cartao[]> {
  const response = await apiFetch('/robos', { signal });
  return (await response.json()) as Cartao[];
}

export async function listarErros(filtros: FiltrosErros, signal?: AbortSignal): Promise<Schemas['Erros']> {
  const params = new URLSearchParams({ dias: String(filtros.dias) });
  if (filtros.robo) params.set('robo', filtros.robo);
  if (filtros.tipo) params.set('tipo', filtros.tipo);
  if (filtros.cursor) params.set('cursor', filtros.cursor);
  const response = await apiFetch(`/robos/erros?${params}`, { signal });
  return (await response.json()) as Schemas['Erros'];
}

export async function lerDetalheErro(erro: Pick<ErroRobo, 'origem' | 'id'>, signal?: AbortSignal) {
  const response = await apiFetch(
    `/robos/erros/${erro.origem}/${encodeURIComponent(erro.id)}`,
    { signal },
  );
  return (await response.json()) as DetalheErro;
}

/** Seletores sugeridos pela IA (confiança ≥ 0,7), só para o gestor; nunca aplicados sozinhos. */
export async function listarSeletoresPropostos(signal?: AbortSignal): Promise<SeletorProposto[]> {
  const response = await apiFetch('/robos/seletores-propostos', { signal });
  return (await response.json()) as SeletorProposto[];
}

export async function lerCatalogo(signal?: AbortSignal): Promise<Catalogo> {
  const response = await apiFetch('/robos/catalogo', { signal });
  return (await response.json()) as Catalogo;
}

export async function acionarRobo(robo: NomeRobo): Promise<void> {
  await apiFetch(`/robos/${robo}/pedidos`, { method: 'POST' });
}

let catalogoEmMemoria: Promise<Catalogo> | null = null;

/** Catálogo de códigos, lido uma vez por sessão; falha vira catálogo vazio (a tela mostra o código cru). */
export function useCatalogo(): Catalogo {
  const [catalogo, setCatalogo] = useState<Catalogo>({});
  useEffect(() => {
    let ativo = true;
    catalogoEmMemoria ??= lerCatalogo().catch(() => {
      catalogoEmMemoria = null;
      return {};
    });
    void catalogoEmMemoria.then((c) => {
      if (ativo) setCatalogo(c);
    });
    return () => {
      ativo = false;
    };
  }, []);
  return catalogo;
}

/** Só para testes: esquece o catálogo guardado. */
export function limparCatalogoEmMemoria() {
  catalogoEmMemoria = null;
}
