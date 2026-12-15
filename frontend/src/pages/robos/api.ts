import { useEffect, useRef, useState } from 'react';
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
  /** Pedidos esperando disparo (spec 034); 0 nas rotinas. */
  esperando: number;
  /** Por que o robô não pode ser disparado, em português. */
  bloqueio: string | null;
};

export interface Semana {
  inicio: string;
  preparados: number;
  esperando: number;
  dias: { data: string; preparados: number }[];
}

export type SituacaoFila = 'esperando' | 'na_fila' | 'rodando' | 'previa_pronta' | 'bloqueado';

export interface ItemFila {
  par_id: string;
  pedido_id: string;
  protocolo: string;
  corretora: string;
  desde: string;
  situacao: SituacaoFila;
  motivo: string | null;
  /** Desfecho da última preparação do par; null se nunca foi preparado. */
  preparo_situacao: string | null;
  preparo_motivo: string | null;
}

export interface Recusado {
  par_id: string;
  motivo: string;
}

export interface RespostaDisparo {
  disparados: number;
  ignorados: Recusado[];
}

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
export const REFETCH_DISPARO_MS = 5_000;

export const SEGURADORAS: readonly NomeRobo[] = ['excelsior', 'suhai', 'bradesco_cadastro', 'mapfre'];
export const ROTINAS: readonly NomeRobo[] = ['bradesco', 'canario', 'backup'];
export const ROBOS: readonly NomeRobo[] = [...SEGURADORAS, ...ROTINAS];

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

export async function lerSemana(signal?: AbortSignal): Promise<Semana> {
  const response = await apiFetch('/robos/semana', { signal });
  return (await response.json()) as Semana;
}

export async function listarFila(robo: NomeRobo, signal?: AbortSignal): Promise<ItemFila[]> {
  const response = await apiFetch(`/robos/${robo}/fila`, { signal });
  return (await response.json()) as ItemFila[];
}

/** Só prepara a prévia: o envio à seguradora continua pedindo a aprovação do gestor. */
export async function dispararRobo(robo: NomeRobo): Promise<RespostaDisparo> {
  const response = await apiFetch(`/robos/${robo}/disparar`, { method: 'POST' });
  return (await response.json()) as RespostaDisparo;
}

export interface LeituraRobo {
  /** null: nunca foi lida com sucesso. */
  fila: ItemFila[] | null;
  rodadas: Rodada[] | null;
  /** Início da última leitura boa do estado e da fila; diz se ela já enxerga um disparo. */
  lidaEm: number;
}

export interface Visao {
  cartoes: Cartao[] | null;
  robos: Partial<Record<NomeRobo, LeituraRobo>>;
}

/** Estado, fila e rodadas dos robôs. A parte que falha mantém a leitura anterior e não derruba as outras. */
export async function lerVisao(
  robos: readonly NomeRobo[],
  signal: AbortSignal,
  anterior: Visao | null,
): Promise<Visao> {
  const lidaEm = Date.now();
  const tentar = async <T>(leitura: Promise<T>): Promise<T | null> => {
    try {
      return await leitura;
    } catch (error: unknown) {
      if (signal.aborted || (error instanceof ApiError && error.status === 401)) throw error;
      return null;
    }
  };
  const [cartoes, leituras] = await Promise.all([
    tentar(listarRobos(signal)),
    Promise.all(
      robos.map(async (robo): Promise<[NomeRobo, ItemFila[] | null, Rodada[] | null]> => {
        const [fila, rodadas] = await Promise.all([
          SEGURADORAS.includes(robo) ? tentar(listarFila(robo, signal)) : [],
          tentar(listarRodadas(robo, signal)),
        ]);
        return [robo, fila, rodadas];
      }),
    ),
  ]);
  const visao: Visao = { cartoes: cartoes ?? anterior?.cartoes ?? null, robos: {} };
  for (const [robo, fila, rodadas] of leituras) {
    const antes = anterior?.robos[robo];
    visao.robos[robo] = {
      fila: fila ?? antes?.fila ?? null,
      rodadas: rodadas ?? antes?.rodadas ?? null,
      lidaEm: cartoes && fila ? lidaEm : (antes?.lidaEm ?? 0),
    };
  }
  return visao;
}

/** Lê agora, a cada `intervaloMs` e quando `recarga` muda. Falha mantém o último dado. `ler` precisa ser estável. */
export function useConsulta<T>(
  ler: (signal: AbortSignal, anterior: T | null) => Promise<T>,
  {
    onUnauthorized,
    recarga,
    intervaloMs = REFETCH_ROBOS_MS,
  }: { onUnauthorized: () => void; recarga: number; intervaloMs?: number },
): { dados: T | null; erro: boolean } {
  const [estado, setEstado] = useState<{ dados: T | null; erro: boolean }>({ dados: null, erro: false });
  const ultimo = useRef<T | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let ocupado = false;
    const carregar = async () => {
      if (ocupado) return;
      ocupado = true;
      try {
        const dados = await ler(controller.signal, ultimo.current);
        if (controller.signal.aborted) return;
        ultimo.current = dados;
        setEstado({ dados, erro: false });
      } catch (error: unknown) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        else setEstado({ dados: ultimo.current, erro: true });
      } finally {
        ocupado = false;
      }
    };
    void carregar();
    const timer = window.setInterval(() => void carregar(), intervaloMs);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [ler, recarga, intervaloMs, onUnauthorized]);

  return estado;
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
