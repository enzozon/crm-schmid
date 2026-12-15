import { useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];

export type ResultadoRodada = 'ok' | 'parcial' | 'erro';

export interface UltimaRodadaResumo {
  resultado: ResultadoRodada;
  terminada_em: string;
}

export type Cartao = Schemas['Cartao'] & {
  dias_sem_falha?: number | null;
  ultima_rodada?: UltimaRodadaResumo | null;
};

export type ErroRobo = Schemas['ErroRobo'];
export type DetalheErro = Schemas['DetalheErro'];
export type Orientacao = Schemas['Orientacao'];
export type SeletorProposto = Schemas['SeletorProposto'];
export type NomeRobo = Cartao['robo'];
export type TipoErro = ErroRobo['tipo'];
export type Catalogo = Record<string, Orientacao>;

export interface MotivoInfo {
  titulo: string;
  explicacao: string;
  acao: string;
}

export type Motivos = Record<string, MotivoInfo>;

export interface Rodada {
  id: string;
  robo: NomeRobo;
  iniciada_em: string;
  terminada_em: string;
  duracao_s: number;
  resultado: ResultadoRodada;
  resumo: string;
  motivo: string | null;
  motivo_info: MotivoInfo | null;
  detalhe: Record<string, unknown>;
  prints: number;
}

export const REFETCH_ROBOS_MS = 30_000;

export interface FiltrosErros {
  robo?: NomeRobo;
  tipo?: TipoErro;
  dias: 7 | 30;
  cursor?: string;
}

function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export async function listarRobos(signal?: AbortSignal): Promise<Cartao[]> {
  const response = await apiFetch('/robos', { signal });
  return (await response.json()) as Cartao[];
}

function ehRodadaValida(item: unknown): item is Rodada {
  if (typeof item !== 'object' || item === null) return false;
  const r = item as Partial<Rodada>;
  return (
    typeof r.id === 'string' &&
    typeof r.terminada_em === 'string' &&
    (r.resultado === 'ok' || r.resultado === 'parcial' || r.resultado === 'erro')
  );
}

export async function listarRodadas(robo: string, signal?: AbortSignal): Promise<Rodada[]> {
  const response = await apiFetch(`/robos/${encodeURIComponent(robo)}/rodadas`, { signal });
  const data = (await response.json()) as unknown;
  return Array.isArray(data) ? data.filter(ehRodadaValida) : [];
}

export async function lerMotivos(signal?: AbortSignal): Promise<Motivos> {
  const response = await apiFetch('/robos/motivos', { signal });
  return (await response.json()) as Motivos;
}

export async function lerPrintRodada(
  robo: string,
  rodadaId: string,
  n: number,
  signal?: AbortSignal,
): Promise<Blob> {
  const response = await apiFetch(
    `/robos/${encodeURIComponent(robo)}/rodadas/${encodeURIComponent(rodadaId)}/prints/${n}`,
    { signal },
  );
  return response.blob();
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

export function useRobos(
  onUnauthorized: () => void,
  recarga = 0,
  intervaloMs = REFETCH_ROBOS_MS,
): { cartoes: Cartao[] | null; erro: boolean } {
  const [estado, setEstado] = useState<{ cartoes: Cartao[] | null; erro: boolean }>({
    cartoes: null,
    erro: false,
  });

  useEffect(() => {
    let controller = new AbortController();
    const carregar = () => {
      controller.abort();
      controller = new AbortController();
      listarRobos(controller.signal)
        .then((lista) => {
          setEstado({ cartoes: lista, erro: false });
        })
        .catch((error: unknown) => {
          if (abortado(error)) return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized();
            return;
          }
          setEstado((atual) => ({
            cartoes: atual.cartoes,
            erro: atual.cartoes === null,
          }));
        });
    };

    carregar();
    const timer = intervaloMs > 0 ? window.setInterval(carregar, intervaloMs) : null;
    return () => {
      if (timer !== null) window.clearInterval(timer);
      controller.abort();
    };
  }, [recarga, intervaloMs, onUnauthorized]);

  return estado;
}

export function useRodadas(
  robo: string,
  options?: {
    onUnauthorized?: () => void;
    recarga?: number;
    intervaloMs?: number;
  },
): {
  rodadas: Rodada[] | null;
  carregando: boolean;
  erro: boolean;
  naoEncontrado: boolean;
} {
  const onUnauthorized = options?.onUnauthorized;
  const recarga = options?.recarga ?? 0;
  const intervaloMs = options?.intervaloMs ?? REFETCH_ROBOS_MS;
  const chave = `${robo}|${recarga}`;

  const [estado, setEstado] = useState<{
    chave: string;
    rodadas: Rodada[] | null;
    erro: boolean;
    naoEncontrado: boolean;
  }>({
    chave: '',
    rodadas: null,
    erro: false,
    naoEncontrado: false,
  });

  useEffect(() => {
    let controller = new AbortController();
    const carregar = () => {
      controller.abort();
      controller = new AbortController();
      listarRodadas(robo, controller.signal)
        .then((lista) => {
          setEstado({
            chave,
            rodadas: Array.isArray(lista) ? lista : [],
            erro: false,
            naoEncontrado: false,
          });
        })
        .catch((error: unknown) => {
          if (abortado(error)) return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized?.();
            return;
          }
          if (error instanceof ApiError && error.status === 404) {
            setEstado({ chave, rodadas: null, erro: false, naoEncontrado: true });
            return;
          }
          setEstado((atual) => ({
            chave,
            rodadas: atual.chave === chave ? atual.rodadas : null,
            erro: atual.chave === chave && atual.rodadas !== null ? false : true,
            naoEncontrado: false,
          }));
        });
    };

    carregar();
    const timer = intervaloMs > 0 ? window.setInterval(carregar, intervaloMs) : null;
    return () => {
      if (timer !== null) window.clearInterval(timer);
      controller.abort();
    };
  }, [robo, chave, intervaloMs, onUnauthorized]);

  const resolvido = estado.chave === chave;
  return {
    rodadas: resolvido ? estado.rodadas : null,
    carregando: !resolvido,
    erro: resolvido ? estado.erro : false,
    naoEncontrado: resolvido ? estado.naoEncontrado : false,
  };
}

let catalogoEmMemoria: Promise<Catalogo> | null = null;
let motivosEmMemoria: Promise<Motivos> | null = null;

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

/** Dicionário de motivos das rodadas, lido uma vez por sessão; falha vira mapa vazio. */
export function useMotivos(): Motivos {
  const [motivos, setMotivos] = useState<Motivos>({});
  useEffect(() => {
    let ativo = true;
    motivosEmMemoria ??= lerMotivos().catch(() => {
      motivosEmMemoria = null;
      return {};
    });
    void motivosEmMemoria.then((m) => {
      if (ativo) setMotivos(m);
    });
    return () => {
      ativo = false;
    };
  }, []);
  return motivos;
}

/** Só para testes: esquece o catálogo guardado. */
export function limparCatalogoEmMemoria() {
  catalogoEmMemoria = null;
}

/** Só para testes: esquece os motivos guardados. */
export function limparMotivosEmMemoria() {
  motivosEmMemoria = null;
}
