import { useEffect, useRef, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import type { Elemento } from '../../components/ElementoProvavel';
import type { CampoComErro } from '../cadastros/api';

export type NomeRobo =
  | 'excelsior'
  | 'canario'
  | 'bradesco'
  | 'backup'
  | 'mapfre'
  | 'suhai'
  | 'bradesco_cadastro'
  | 'zurich'
  | 'metlife'
  | 'youse';

export type EstadoRobo = 'no_ar' | 'parado' | 'sem_dados' | 'com_erro';
export type ResultadoRodada = 'ok' | 'parcial' | 'erro';
export type EtapaPedido = 'falta_dado' | 'pronto' | 'previa' | 'esperando';
export type SituacaoFila = 'esperando' | 'na_fila' | 'rodando' | 'previa_pronta' | 'bloqueado';
export type OrigemErro = 'canario' | 'execucao' | 'pedido' | 'coleta';
export type TipoErro = 'tecnico' | 'dado' | 'bloqueio';

export const ETAPAS_PEDIDO: readonly EtapaPedido[] = ['falta_dado', 'pronto', 'previa', 'esperando'];

export interface EtapasRobo {
  falta_dado: number;
  pronto: number;
  previa: number;
  esperando: number;
}

export interface SeteDiasRobo {
  preparados: number;
  enviados: number;
  falhas: number;
}

export interface VersaoRobo {
  codigo: string;
  data: string;
  atual: boolean;
}

export interface UltimoErro {
  codigo: string;
  em: string;
  resolvida: boolean;
  campos?: CampoComErro[];
}

export interface UltimaRodadaResumo {
  resultado: ResultadoRodada;
  terminada_em: string;
}

export interface Cartao {
  robo: NomeRobo;
  estado: EstadoRobo;
  ultimo_batimento: string | null;
  ultima_execucao: string | null;
  proxima_execucao: string | null;
  taxa_7d: number | null;
  taxa_30d: number | null;
  ultimo_erro: UltimoErro | null;
  /** Só no canário: seguradoras com falha ainda aberta. */
  canario_falhas?: NomeRobo[];
  bloqueio: string | null;
  acionavel: boolean;
  pedido_pendente: boolean;
  /** Rotina com pedido sendo executado agora (seguradora usa a fila). */
  rodando?: boolean;
  ultima_rodada?: UltimaRodadaResumo | null;
  etapas: EtapasRobo | null;
  sete_dias: SeteDiasRobo | null;
  envio_real: boolean | null;
  pausado_motivo: string | null;
  versao: VersaoRobo | null;
  /** Última prévia pronta, ainda que vencida; null se nunca houve. */
  ultima_previa_em: string | null;
}

export interface ItemFila {
  par_id: string;
  pedido_id: string;
  protocolo: string;
  corretora: string;
  desde: string;
  etapa: EtapaPedido;
  situacao: SituacaoFila | null;
  motivo: string | null;
  faltas: string[];
  /** Desfecho da última preparação do par; null se nunca foi preparado. */
  preparo_situacao: string | null;
  preparo_motivo: string | null;
  campos?: CampoComErro[];
}

export interface Recusado {
  par_id: string;
  motivo: string;
  faltas?: { rotulo: string }[] | null;
}

export interface RespostaDisparo {
  disparados: number;
  ignorados: Recusado[];
}

export interface LinkCompletar {
  link: string;
  expira_em: string;
}

export interface Orientacao {
  robo: NomeRobo;
  tipo: TipoErro;
  titulo: string;
  o_que_aconteceu: string;
  como_corrigir: string;
}

export type Catalogo = Record<string, Orientacao>;

export interface ErroRobo {
  codigo: string;
  em: string;
  origem: OrigemErro;
  id: string;
  robo: NomeRobo;
  tipo: TipoErro;
  titulo: string;
  par_id: string | null;
  resolvida: boolean;
  pedido_id: string | null;
  protocolo: string | null;
  corretora: string | null;
  /** Seguradora testada, nas falhas do canário. */
  seguradora?: NomeRobo | null;
  campos?: CampoComErro[];
}

export interface PaginaErros {
  itens: ErroRobo[];
  proximo: string | null;
}

export interface DiagnosticoIA {
  causa: string;
  explicacao_pt: string;
  seletor_sugerido?: string | null;
  confianca: number;
  elemento_provavel?: Elemento | null;
}

export interface DetalheErro extends ErroRobo {
  o_que_aconteceu: string;
  como_corrigir: string;
  tentativas: number | null;
  seletores_falhos: string[] | null;
  passo?: string | null;
  diagnostico?: DiagnosticoIA | null;
}

export interface SeletorProposto {
  execucao_id: string;
  em: string;
  passo?: string | null;
  seletor_sugerido: string;
  confianca: number;
  explicacao_pt: string;
}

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
  campos?: CampoComErro[];
}

export const REFETCH_ROBOS_MS = 30_000;
export const REFETCH_DISPARO_MS = 5_000;

export const SEGURADORAS: readonly NomeRobo[] = ['excelsior', 'suhai', 'bradesco_cadastro', 'mapfre', 'zurich', 'metlife', 'youse'];
export const ROTINAS: readonly NomeRobo[] = ['bradesco', 'canario', 'backup'];
export const ROBOS: readonly NomeRobo[] = [...SEGURADORAS, ...ROTINAS];

export interface FiltrosErros {
  robo?: NomeRobo;
  tipo?: TipoErro;
  dias: 7 | 30;
  todos?: boolean;
  cursor?: string;
}

export async function listarRobos(signal?: AbortSignal): Promise<Cartao[]> {
  const response = await apiFetch('/robos', { signal });
  const data = (await response.json()) as unknown;
  if (!Array.isArray(data)) {
    throw new Error('Resposta inválida em /robos');
  }
  return data as Cartao[];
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
  if (!Array.isArray(data)) {
    throw new Error('Resposta inválida em /rodadas');
  }
  return data.filter(ehRodadaValida);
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

function ehErroRoboValido(item: unknown): item is ErroRobo {
  if (typeof item !== 'object' || item === null) return false;
  const e = item as Partial<ErroRobo>;
  return (
    typeof e.id === 'string' &&
    typeof e.codigo === 'string' &&
    typeof e.em === 'string' &&
    typeof e.robo === 'string' &&
    typeof e.resolvida === 'boolean'
  );
}

export async function listarErros(filtros: FiltrosErros, signal?: AbortSignal): Promise<PaginaErros> {
  const params = new URLSearchParams({ dias: String(filtros.dias) });
  if (filtros.robo) params.set('robo', filtros.robo);
  if (filtros.tipo) params.set('tipo', filtros.tipo);
  if (filtros.todos) params.set('todos', 'true');
  if (filtros.cursor) params.set('cursor', filtros.cursor);
  const response = await apiFetch(`/robos/erros?${params}`, { signal });
  const data = (await response.json()) as unknown;
  if (
    typeof data !== 'object' ||
    data === null ||
    !('itens' in data) ||
    !Array.isArray((data as { itens: unknown }).itens)
  ) {
    throw new Error('Resposta inválida em /robos/erros');
  }
  const bruto = (data as { itens: unknown[]; proximo?: unknown }).itens;
  if (bruto.some((item) => !ehErroRoboValido(item))) {
    throw new Error('Itens de /robos/erros sem campos da spec 035');
  }
  const proximo = (data as { proximo?: unknown }).proximo;
  return {
    itens: bruto as ErroRobo[],
    proximo: typeof proximo === 'string' ? proximo : null,
  };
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

function ehItemFilaValido(item: unknown): item is ItemFila {
  if (typeof item !== 'object' || item === null) return false;
  const i = item as Partial<ItemFila>;
  return (
    typeof i.par_id === 'string' &&
    typeof i.pedido_id === 'string' &&
    typeof i.protocolo === 'string' &&
    typeof i.corretora === 'string' &&
    typeof i.desde === 'string' &&
    typeof i.etapa === 'string' &&
    (ETAPAS_PEDIDO as readonly string[]).includes(i.etapa) &&
    Array.isArray(i.faltas)
  );
}

export async function listarFila(robo: NomeRobo, signal?: AbortSignal): Promise<ItemFila[]> {
  const response = await apiFetch(`/robos/${encodeURIComponent(robo)}/fila`, { signal });
  const data = (await response.json()) as unknown;
  if (!Array.isArray(data) || data.some((item) => !ehItemFilaValido(item))) {
    throw new Error('Resposta inválida em /fila');
  }
  return data;
}

/** Só prepara a prévia: nada é enviado à seguradora. Rotinas continuam sem corpo. */
export async function dispararRobo(
  robo: NomeRobo,
  parIds?: readonly string[],
): Promise<RespostaDisparo> {
  const ehSeguradora = SEGURADORAS.includes(robo);
  const response = await apiFetch(`/robos/${encodeURIComponent(robo)}/disparar`, {
    method: 'POST',
    body: ehSeguradora ? { par_ids: [...(parIds ?? [])] } : undefined,
  });
  return (await response.json()) as RespostaDisparo;
}

/** Pausa (motivo 3..200) ou volta a ligar (null) um robô de seguradora; apenas gestor. */
export async function pausarRobo(robo: NomeRobo, motivo: string | null): Promise<void> {
  await apiFetch(`/robos/${encodeURIComponent(robo)}/pausa`, {
    method: 'PUT',
    body: { motivo },
  });
}

/** Gera novo link de completar (invalida o anterior); nunca gravar em storage ou log. */
export async function gerarLinkPedido(pedidoId: string): Promise<LinkCompletar> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(pedidoId)}/link`, {
    method: 'POST',
  });
  return (await response.json()) as LinkCompletar;
}

export interface LeituraRobo {
  /** null: falhou ao carregar ou ainda sem resposta válida. */
  fila: ItemFila[] | null;
  rodadas: Rodada[] | null;
  /** Início da última leitura boa do estado e da fila; diz se ela já enxerga um disparo. */
  lidaEm: number;
}

/** Coleta da Justos e leitura das corretoras (#462): só o que a origem registra. */
export type Fonte = components['schemas']['Fonte'];

/** Saúde das rotinas (#575): a rota fica fora do OpenAPI, por isso o tipo é escrito aqui. */
export type SituacaoRotina = 'com_erro' | 'atrasada' | 'sem_registro' | 'sem_prazo' | 'em_dia';
export interface Rotina {
  id: string;
  nome: string;
  ultima_boa: string | null;
  ultima_tentativa: string | null;
  situacao: SituacaoRotina;
}

export interface Visao {
  /** Início da última leitura em que tudo respondeu. */
  boaEm: number;
  /** Alguma leitura falhou depois da primeira carga; os dados são da `boaEm`. */
  semAtualizacao: boolean;
  cartoes: Cartao[] | null;
  robos: Partial<Record<NomeRobo, LeituraRobo>>;
  fontes: Fonte[] | null;
}

export interface VisaoApi {
  cartoes: Cartao[] | null;
  filas: Partial<Record<NomeRobo, unknown[]>> | null;
  rodadas: Partial<Record<NomeRobo, unknown[]>>;
  fontes?: Fonte[] | null;
}

export async function obterVisaoApi(signal?: AbortSignal): Promise<VisaoApi> {
  const response = await apiFetch('/robos/visao', { signal });
  const data = (await response.json()) as unknown;
  if (typeof data !== 'object' || data === null || !('rodadas' in data)) {
    throw new Error('Resposta inválida em /robos/visao');
  }
  return data as VisaoApi;
}

/** Estado, fila e rodadas dos robôs numa chamada única (P3). A parte que falha não derruba as outras. */
export async function lerVisao(
  robos: readonly NomeRobo[],
  signal: AbortSignal,
  anterior: Visao | null,
): Promise<Visao> {
  const lidaEm = Date.now();
  let bruto: VisaoApi | null = null;
  try {
    bruto = await obterVisaoApi(signal);
  } catch (error: unknown) {
    if (signal.aborted || (error instanceof ApiError && error.status === 401)) throw error;
    bruto = null;
  }

  const cartoes = bruto && Array.isArray(bruto.cartoes) ? bruto.cartoes : null;
  const leituras = robos.map((robo): [NomeRobo, ItemFila[] | null, Rodada[] | null] => {
    if (!bruto) return [robo, null, null];
    const filaBruta = SEGURADORAS.includes(robo) ? bruto.filas?.[robo] : [];
    const fila = Array.isArray(filaBruta)
      ? filaBruta.some((item) => !ehItemFilaValido(item))
        ? null
        : (filaBruta as ItemFila[])
      : null;
    const rodadasBrutas = bruto.rodadas?.[robo];
    const rodadas = Array.isArray(rodadasBrutas) ? rodadasBrutas.filter(ehRodadaValida) : null;
    return [robo, fila, rodadas];
  });

  const falhou = !cartoes || leituras.some(([, fila, rodadas]) => !fila || !rodadas);
  const visao: Visao = {
    boaEm: falhou ? (anterior?.boaEm ?? lidaEm) : lidaEm,
    semAtualizacao: falhou && anterior !== null,
    cartoes: cartoes ?? anterior?.cartoes ?? null,
    fontes: (Array.isArray(bruto?.fontes) ? bruto.fontes : null) ?? anterior?.fontes ?? null,
    robos: {},
  };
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

/** Lê agora, a cada `intervaloMs` e quando `recarga` muda. Pausa com aba escondida e atualiza ao voltar. */
export function useConsulta<T>(
  ler: (signal: AbortSignal, anterior: T | null) => Promise<T>,
  {
    onUnauthorized,
    recarga,
    intervaloMs = REFETCH_ROBOS_MS,
  }: { onUnauthorized: () => void; recarga: number; intervaloMs?: number },
): { dados: T | null; erro: boolean; ciclo: number } {
  // `ciclo` cresce a cada leitura concluída (inclusive a recarga manual): quem depende dela atualiza junto.
  const [estado, setEstado] = useState<{ dados: T | null; erro: boolean; ciclo: number }>({
    dados: null,
    erro: false,
    ciclo: 0,
  });
  const ultimo = useRef<T | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let ocupado = false;
    const carregar = async () => {
      if (ocupado || document.hidden) return;
      ocupado = true;
      try {
        const dados = await ler(controller.signal, ultimo.current);
        if (controller.signal.aborted) return;
        ultimo.current = dados;
        setEstado((antes) => ({ dados, erro: false, ciclo: antes.ciclo + 1 }));
      } catch (error: unknown) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        else setEstado((antes) => ({ dados: ultimo.current, erro: true, ciclo: antes.ciclo + 1 }));
      } finally {
        ocupado = false;
      }
    };
    let timer = window.setInterval(() => void carregar(), intervaloMs);
    const aoMudarVisibilidade = () => {
      if (document.hidden) return;
      window.clearInterval(timer);
      void carregar();
      timer = window.setInterval(() => void carregar(), intervaloMs);
    };
    document.addEventListener('visibilitychange', aoMudarVisibilidade);
    void carregar();
    return () => {
      document.removeEventListener('visibilitychange', aoMudarVisibilidade);
      window.clearInterval(timer);
      controller.abort();
    };
  }, [ler, recarga, intervaloMs, onUnauthorized]);

  return estado;
}

let catalogoEmMemoria: Promise<Catalogo> | null = null;
let motivosEmMemoria: Promise<Motivos> | null = null;

/** Catálogo de códigos, lido uma vez por sessão; falha vira catálogo vazio. */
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
