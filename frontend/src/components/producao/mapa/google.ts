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
}

const ESPERA = 15_000;
const RETORNO = '__crmMapaPronto';

type Janela = Window & { [RETORNO]?: () => void; gm_authFailure?: () => void };

// Vivem enquanto a página estiver carregada: trocar de aba e voltar reaproveita o mesmo mapa.
let sessao: Promise<MapaGoogle> | null = null;
let chave: string | null = null;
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
    script.src = `https://maps.googleapis.com/maps/api/js?${new URLSearchParams({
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

async function abrir(): Promise<MapaGoogle> {
  if (!temPlaca()) throw new FalhaMapa('sem_placa');
  if (!chave) {
    const abertura = await abrirMapaRegioes().catch(() => {
      throw new FalhaMapa('indisponivel');
    });
    if (!abertura.pode_abrir || !abertura.chave)
      throw new FalhaMapa(abertura.motivo ?? 'sem_chave');
    // Guardada só na memória: se o script falhar, a nova tentativa não conta outra abertura.
    chave = abertura.chave;
  }
  if (!window.google?.maps) await carregarScript(chave);
  const { Map: Mapa, RenderingType } = (await google.maps.importLibrary('maps').catch(() => {
    throw new FalhaMapa('sem_rede');
  })) as google.maps.MapsLibrary;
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
  return { elemento, mapa };
}

/** Uma instância e uma abertura por sessão da tela (regras 10 e 11). */
export function obterMapa(): Promise<MapaGoogle> {
  if (recusada) return Promise.reject(new FalhaMapa('chave_recusada'));
  sessao ??= abrir().catch((e: unknown) => {
    sessao = null;
    throw e instanceof FalhaMapa ? e : new FalhaMapa('sem_rede');
  });
  return sessao;
}
