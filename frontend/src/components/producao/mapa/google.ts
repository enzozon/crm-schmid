import { abrirMapaRegioes, type AberturaMapa } from '../../../api/producao';

/** Por que a tela abriu o 3D no lugar do Google Maps (spec 049, regra 12). */
export type Motivo =
  NonNullable<AberturaMapa['motivo']> | 'chave_recusada' | 'sem_rede' | 'sem_placa' | 'contexto';

export const MOTIVOS: Record<Motivo, string> = {
  limite: 'o limite de aberturas do Google Maps por hoje foi atingido',
  sem_chave: 'a chave do Google Maps não está configurada',
  chave_recusada: 'o Google recusou a chave do mapa',
  indisponivel: 'o contador de aberturas não respondeu',
  sem_rede: 'não foi possível falar com o Google. Confira a internet',
  sem_placa: 'este aparelho não tem placa gráfica compatível',
  contexto: 'a placa gráfica interrompeu o desenho do mapa',
};

export const TENTAR_DE_NOVO: readonly Motivo[] = ['indisponivel', 'sem_rede', 'contexto'];

export class FalhaMapa extends Error {
  readonly motivo: Motivo;
  constructor(motivo: Motivo) {
    super(motivo);
    this.motivo = motivo;
  }
}

export interface MapaGoogle {
  elemento: HTMLDivElement;
  mapa: google.maps.Map;
  /** Resolve com as imagens de fundo na tela: criar o mapa não falha sem elas, e o `idle` vem mesmo assim. */
  desenhado: Promise<unknown>;
}

export const ESPERA = 15_000;
const ENDERECO = 'https://maps.googleapis.com/maps/api/js';
const RETORNO = '__crmMapaPronto';

type Janela = Window & { [RETORNO]?: () => void; gm_authFailure?: () => void };

// Vivem enquanto a página estiver carregada: trocar de aba e voltar reaproveita o mesmo mapa.
let sessao: Promise<MapaGoogle> | null = null;
let chave: string | null = null;
let contagem: Promise<AberturaMapa> | null = null;
let recusada = false;
const ouvintes = new Set<() => void>();

export function temPlaca() {
  if (typeof WebGL2RenderingContext === 'undefined') return false;
  const gl = document.createElement('canvas').getContext('webgl2');
  gl?.getExtension('WEBGL_lose_context')?.loseContext();
  return !!gl;
}

/** O Google avisa a recusa da chave por uma função global, às vezes depois de o mapa abrir. */
export function aoRecusar(ouvinte: () => void) {
  ouvintes.add(ouvinte);
  return () => {
    ouvintes.delete(ouvinte);
  };
}

export function comPrazo<T>(espera: Promise<T>, motivo: Motivo) {
  const prazo = new Promise<never>((_, rejeitar) => {
    setTimeout(rejeitar, ESPERA);
  });
  return Promise.race([espera, prazo]).catch(() => {
    throw new FalhaMapa(motivo);
  });
}

function carregarScript(chaveApi: string) {
  return new Promise<void>((resolve, reject) => {
    const janela = window as Janela;
    const script = document.createElement('script');
    const falhar = () => {
      clearTimeout(limite);
      delete janela[RETORNO];
      script.remove();
      reject(new FalhaMapa('sem_rede'));
    };
    const limite = setTimeout(falhar, ESPERA);
    janela[RETORNO] = () => {
      clearTimeout(limite);
      delete janela[RETORNO];
      resolve();
    };
    janela.gm_authFailure = () => {
      recusada = true;
      ouvintes.forEach((ouvinte) => ouvinte());
    };
    script.async = true;
    script.onerror = falhar;
    script.src = `${ENDERECO}?${new URLSearchParams({
      key: chaveApi,
      v: 'quarterly',
      loading: 'async',
      callback: RETORNO,
      language: 'pt-BR',
      region: 'BR',
      auth_referrer_policy: 'origin',
    })}`;
    document.head.append(script);
  });
}

/** Um pedido por vez ao contador. A chave que chega depois do prazo vale para a tentativa seguinte. */
function contar() {
  contagem ??= abrirMapaRegioes()
    .then((abertura) => {
      // Guardada só na memória: se o script falhar, a nova tentativa não conta outra abertura.
      if (abertura.pode_abrir) chave = abertura.chave;
      return abertura;
    })
    .finally(() => {
      contagem = null;
    });
  return contagem;
}

async function abrir(): Promise<MapaGoogle> {
  if (!temPlaca()) throw new FalhaMapa('sem_placa');
  if (!chave) {
    const { motivo } = await comPrazo(contar(), 'indisponivel');
    if (!chave) throw new FalhaMapa(motivo ?? 'sem_chave');
  }
  if (!window.google?.maps) await carregarScript(chave);
  const { Map: Mapa, RenderingType } = (await comPrazo(
    google.maps.importLibrary('maps'),
    'sem_rede',
  )) as google.maps.MapsLibrary;
  if (recusada) throw new FalhaMapa('chave_recusada');
  const elemento = document.createElement('div');
  elemento.className = 'google-tela';
  const mapa = new Mapa(elemento, {
    center: { lat: -19.6, lng: -40.6 },
    zoom: 7,
    renderingType: RenderingType.RASTER,
    gestureHandling: 'cooperative',
    clickableIcons: false,
    streetViewControl: false,
    mapTypeControl: false,
    fullscreenControl: false,
  });
  const desenhado = new Promise<void>((resolve) => {
    mapa.addListener('tilesloaded', () => resolve());
  });
  return { elemento, mapa, desenhado };
}

/** Uma instância e uma abertura por sessão da tela (regras 10 e 11). */
export function obterMapa(): Promise<MapaGoogle> {
  if (recusada) return Promise.reject(new FalhaMapa('chave_recusada'));
  sessao ??= abrir().catch((e: unknown) => {
    descartarMapa();
    throw e instanceof FalhaMapa ? e : new FalhaMapa('sem_rede');
  });
  return sessao;
}

/** O Google que carregou pela metade não se recupera sozinho: a nova tentativa baixa o Google de novo. */
export function descartarMapa() {
  sessao = null;
  delete (window as { google?: unknown }).google;
  document.querySelector(`script[src^="${ENDERECO}"]`)?.remove();
}
