import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AberturaMapa, RegioesProducao } from '../../../api/producao';
import { GESTOR_ME, REFERENCIAS_ATIVAS } from '../../../test/fixtures/producaoFixtures';

interface Camada {
  id: string;
  props: { data: { itens: { id: string }[] }[]; onClick: (info: { object: unknown }) => void };
}
const camada = vi.hoisted(() => ({ props: [] as { layers: Camada[] }[] }));
vi.mock('@deck.gl/google-maps', () => ({
  GoogleMapsOverlay: class {
    setMap() {}
    // Como a real: sem o Google na página, desfazer a camada lança erro.
    finalize() {
      if (!window.google) throw new Error('google is not defined');
    }
    setProps(props: (typeof camada.props)[number]) {
      camada.props.push(props);
    }
  },
}));
vi.mock('./Mapa', () => ({ default: () => <p>Mapa 3D simulado</p> }));

const CHAVE = 'chave-ficticia';
const base = {
  id: 'c1',
  nome: 'Alfa Fictícia',
  responsavel_id: 'r1',
  responsavel_nome: 'Equipe Azul',
  municipio: 'Vitória',
  grupo: 'regiao' as const,
  regiao: 'Metropolitana',
  realizado: 1234.56,
  objetivo: 1250,
  pct_real_obj: 80,
  cresc: 12,
  alerta: null,
  posicao_geral: 1,
  posicao_regiao: 1,
  lat: -20.31,
  lng: -40.31,
  precisao: 1,
  trecho: false,
  endereco: null as string | null,
  bairro: null,
  falta: null,
};
const ranking = [base, { ...base, id: 'c2', nome: 'Beta Fictícia', lat: -19.5, precisao: 4 }];
const dados: RegioesProducao = {
  referencia: '2026-11-25',
  periodo: 'mes',
  produto: null,
  divisao: 'micro',
  escopo: 'grupo',
  kpis: {
    total: { valor: 1234.56, fonte: 'mapa_pdf' },
    variacao_mes_anterior: null,
    corretores_ativos: 1,
    regiao_lider: null,
    cresc_total: null,
    cobertura_cresc: null,
  },
  regioes: [],
  corretores: [],
  ranking: [],
  responsaveis: [
    { id: 'r1', nome: 'Equipe Azul', realizado: 1234.56, n_corretores: 2, cor: '#338ced' },
  ],
  faixas: {
    fora_es: { realizado: 0, n_corretores: 0 },
    sem_localizacao: {
      nao_vinculado: 0,
      sem_municipio: 0,
      n_corretores: 0,
      cidades_nao_reconhecidas: [],
    },
    diferenca_nao_discriminada: null,
  },
};

let aberturas = 0;
let mapas = 0;
let placa = true;
let desenha = true;
let desenhar: () => void = () => {};
let verMapa: (visivel: boolean) => void = () => {};
const panTo = vi.fn();
const setOptions = vi.fn();
let zoom = 7;
let sossega = true;
let centro: { lat: () => number; lng: () => number } | null = null;
let clicarMapa: (e: { latLng: { lat: () => number; lng: () => number } }) => void = () => {};
let ampliou: () => void = () => {};
const pedidosFora: string[] = [];

function scripts() {
  return [...document.querySelectorAll<HTMLScriptElement>('script[src*="googleapis"]')];
}

function responderScript() {
  class Mapa {
    constructor() {
      mapas += 1;
    }
    addListener(evento: string, ouvinte: () => void) {
      // Como o real: o mapa sossega (idle) mesmo sem nenhuma imagem de fundo.
      if (evento === 'idle' && sossega) ouvinte();
      if (evento === 'zoom_changed') ampliou = ouvinte;
      if (evento === 'click') clicarMapa = ouvinte as unknown as typeof clicarMapa;
      if (evento === 'tilesloaded') {
        desenhar = ouvinte;
        if (desenha) ouvinte();
      }
      return { remove() {} };
    }
    setOptions = setOptions;
    getZoom = () => zoom;
    getCenter = () => centro;
    setZoom(novo: number) {
      zoom = novo;
      ampliou();
    }
    panTo = panTo;
  }
  vi.stubGlobal('google', {
    maps: { importLibrary: async () => ({ Map: Mapa, RenderingType: { RASTER: 'RASTER' } }) },
  });
  (window as unknown as Record<string, () => void>).__crmMapaPronto!();
}

async function abrir(resposta: AberturaMapa | 'erro' | 'pendurado' | Promise<Response>) {
  window.history.replaceState(null, '', '/producao/bradesco/regioes');
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = new URL(String(input), window.location.origin);
    if (url.hostname.includes('google')) pedidosFora.push(String(url));
    if (url.pathname.endsWith('/auth/me')) return Response.json(GESTOR_ME);
    if (url.pathname.endsWith('/producao/referencias')) return Response.json(REFERENCIAS_ATIVAS);
    if (url.pathname.endsWith('/producao/regioes/mapa')) {
      aberturas += 1;
      if (resposta instanceof Promise) return resposta;
      if (resposta === 'pendurado') return new Promise<Response>(() => {});
      return resposta === 'erro' ? new Response(null, { status: 500 }) : Response.json(resposta);
    }
    if (url.pathname.endsWith('/producao/regioes')) return Response.json(dados);
    return new Response(null, { status: 404 });
  });
  // Módulos novos a cada teste: a sessão do mapa vive no módulo.
  vi.resetModules();
  const { App } = await import('../../../App');
  const { render } = await import('@testing-library/react');
  render(<App />);
  await screen.findByRole('region', { name: 'Ranking de corretoras' }, { timeout: 15000 });
}

const pode: AberturaMapa = { pode_abrir: true, motivo: null, chave: CHAVE };

describe('Mapa das corretoras com Google Maps', () => {
  beforeEach(() => {
    aberturas = 0;
    mapas = 0;
    placa = true;
    desenha = true;
    camada.props = [];
    pedidosFora.length = 0;
    panTo.mockClear();
    setOptions.mockClear();
    zoom = 7;
    sossega = true;
    centro = null;
    dados.ranking = ranking;
    vi.stubGlobal('WebGL2RenderingContext', class {});
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        constructor(avisar: (entradas: { isIntersecting: boolean }[]) => void) {
          verMapa = (isIntersecting) => avisar([{ isIntersecting }]);
        }
        observe() {
          verMapa(true);
        }
        disconnect() {}
      },
    );
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(
      () => (placa ? { getExtension: () => null } : null) as never,
    );
  });
  afterEach(() => {
    vi.doUnmock('./GoogleMapa');
    cleanup();
    scripts().forEach((s) => s.remove());
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  async function abrirGoogle() {
    await abrir(pode);
    await waitFor(() => expect(scripts()).toHaveLength(1));
    await act(async () => responderScript());
    await waitFor(() => expect(camada.props.length).toBeGreaterThan(0));
  }

  it('vinte trocas de filtro, modo e aba geram uma abertura e uma instância', async () => {
    await abrirGoogle();
    for (let i = 0; i < 5; i += 1) {
      fireEvent.click(screen.getByRole('button', { name: i % 2 ? 'Mês' : 'Acumulado do ano' }));
      fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
      fireEvent.click(screen.getByRole('button', { name: '3D' }));
      expect(await screen.findByText('Mapa 3D simulado')).toBeVisible();
      expect(document.querySelector('.google-tela')).toBeNull();
      fireEvent.click(screen.getByRole('button', { name: 'Pinos' }));
      await waitFor(() => expect(document.querySelector('.google-tela')).not.toBeNull());
      expect(screen.queryByText('Mapa 3D simulado')).toBeNull();
    }
    // Sair da aba Regiões e voltar.
    fireEvent.click(screen.getByRole('link', { name: 'Histórico' }));
    await waitFor(() => expect(document.querySelector('.google-tela')).toBeNull());
    fireEvent.click(screen.getByRole('link', { name: 'Regiões' }));
    await waitFor(() => expect(document.querySelector('.google-tela')).not.toBeNull(), {
      timeout: 5000,
    });
    expect([aberturas, mapas, scripts().length]).toEqual([1, 1, 1]);
  });

  it('o pedido ao Google não leva nome, endereço nem valor', async () => {
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: /Alfa Fictícia/ }));
    expect(panTo).toHaveBeenCalledWith({ lat: -20.31, lng: -40.31 });
    const url = new URL(scripts()[0]!.src);
    expect(url.origin).toBe('https://maps.googleapis.com');
    expect(Object.fromEntries(url.searchParams)).toEqual({
      key: CHAVE,
      v: 'quarterly',
      loading: 'async',
      callback: '__crmMapaPronto',
      language: 'pt-BR',
      region: 'BR',
      auth_referrer_policy: 'origin',
    });
    expect(pedidosFora).toEqual([]);
  });

  it.each([
    ['limite', /limite de aberturas/],
    ['sem_chave', /chave do Google Maps não está configurada/],
    ['indisponivel', /contador de aberturas não respondeu/],
  ] as const)('sem poder abrir (%s), vai para o 3D com o motivo', async (motivo, texto) => {
    await abrir({ pode_abrir: false, motivo, chave: null });
    expect(await screen.findByText(texto)).toBeVisible();
    expect(await screen.findByText('Mapa 3D simulado')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Pinos' })).toBeDisabled();
    expect(scripts()).toHaveLength(0);
  });

  it('erro no contador não abre o Google', async () => {
    await abrir('erro');
    expect(await screen.findByText(/contador de aberturas não respondeu/)).toBeVisible();
    expect(scripts()).toHaveLength(0);
  });

  it('sem rede vai para o 3D e a nova tentativa não conta outra abertura', async () => {
    await abrir(pode);
    await waitFor(() => expect(scripts()).toHaveLength(1));
    await act(async () => {
      scripts()[0]!.dispatchEvent(new Event('error'));
    });
    expect(await screen.findByText(/não foi possível falar com o Google/)).toBeVisible();
    expect(await screen.findByText('Mapa 3D simulado')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(scripts()).toHaveLength(1));
    await act(async () => responderScript());
    await waitFor(() => expect(mapas).toBe(1));
    expect(aberturas).toBe(1);
  });

  it('sem placa gráfica não gasta abertura', async () => {
    placa = false;
    await abrir(pode);
    expect(await screen.findByText(/não tem placa gráfica compatível/)).toBeVisible();
    expect([aberturas, scripts().length]).toEqual([0, 0]);
  });

  it('contexto perdido vai para o 3D e volta sem outra abertura', async () => {
    await abrirGoogle();
    const canvas = document.createElement('canvas');
    document.querySelector('.google-tela')!.append(canvas);
    act(() => {
      canvas.dispatchEvent(new Event('webglcontextlost'));
    });
    expect(await screen.findByText(/interrompeu o desenho/)).toBeVisible();
    expect(await screen.findByText('Mapa 3D simulado')).toBeVisible();
    expect(document.querySelector('.google-tela')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(document.querySelector('.google-tela')).not.toBeNull());
    expect([aberturas, mapas]).toEqual([1, 1]);
  });

  it('chave recusada depois de abrir vai para o 3D', async () => {
    await abrirGoogle();
    act(() => (window as unknown as { gm_authFailure: () => void }).gm_authFailure());
    const aviso = await screen.findByText(/Google recusou a chave/);
    expect(aviso).toBeVisible();
    expect(aviso).not.toHaveTextContent(CHAVE);
    expect(within(document.body).queryByText('Tentar o Google Maps')).toBeNull();
  });

  const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

  async function abrirSemDesenhar() {
    desenha = false;
    await abrir(pode);
    await waitFor(() => expect(scripts()).toHaveLength(1));
    vi.useFakeTimers();
    await act(async () => responderScript());
    await avancar(0);
    expect(mapas).toBe(1);
  }

  it('mapa parado (idle) sem imagem de fundo vai para o 3D em 15 s, e a nova tentativa recupera', async () => {
    await abrirSemDesenhar();
    expect(screen.getByText('Abrindo o Google Maps…')).toBeVisible();
    await avancar(14_000);
    expect(screen.queryByText('Mapa 3D simulado')).toBeNull();
    await avancar(1_500);
    expect(screen.getByText(/não foi possível falar com o Google/)).toBeVisible();
    expect(screen.getByText('Mapa 3D simulado')).toBeVisible();
    vi.useRealTimers();
    desenha = true;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(scripts()).toHaveLength(1));
    await act(async () => responderScript());
    await waitFor(() => expect(camada.props.length).toBeGreaterThan(0));
    expect(screen.queryByText('Abrindo o Google Maps…')).toBeNull();
    expect(aberturas).toBe(1);
  });

  it('o prazo do desenho não corre com o mapa fora da área visível', async () => {
    await abrirSemDesenhar();
    await avancar(5_000);
    act(() => verMapa(false));
    await avancar(60_000);
    expect(screen.queryByText('Mapa 3D simulado')).toBeNull();
    act(() => verMapa(true));
    await avancar(5_000);
    expect(screen.queryByText('Mapa 3D simulado')).toBeNull();
    await act(async () => desenhar());
    await avancar(60_000);
    expect(screen.queryByText('Abrindo o Google Maps…')).toBeNull();
    expect(screen.queryByText('Mapa 3D simulado')).toBeNull();
    expect(camada.props.length).toBeGreaterThan(0);
  });

  it('falha ao baixar o pedaço do Google abre o 3D e mantém a página', async () => {
    vi.doMock('./GoogleMapa', () => {
      throw new TypeError('Failed to fetch dynamically imported module');
    });
    await abrir(pode);
    expect(await screen.findByText(/não foi possível falar com o Google/)).toBeVisible();
    expect(await screen.findByText('Mapa 3D simulado')).toBeVisible();
    expect(screen.getByRole('region', { name: 'Indicadores principais' })).toBeVisible();
    expect([aberturas, scripts().length]).toEqual([0, 0]);
    vi.doUnmock('./GoogleMapa');
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(scripts()).toHaveLength(1));
  });

  it('pedaço do Google que não responde em 15 s abre o 3D, e a falha tardia não muda a tela', async () => {
    let cair: (erro: Error) => void = () => {};
    vi.doMock('./GoogleMapa', () => new Promise((_, rejeitar) => (cair = rejeitar)));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir(pode);
    expect(await screen.findByText('Carregando mapa…')).toBeVisible();
    await avancar(15_500);
    expect(screen.getByText(/não foi possível falar com o Google/)).toBeVisible();
    expect(screen.getByText('Mapa 3D simulado')).toBeVisible();
    await act(async () => cair(new TypeError('Failed to fetch dynamically imported module')));
    await avancar(1_000);
    expect(screen.getByText('Mapa 3D simulado')).toBeVisible();
    vi.useRealTimers();
    vi.doUnmock('./GoogleMapa');
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(scripts()).toHaveLength(1));
    expect(aberturas).toBe(1);
  });

  it('o calor de perto esconde o nome de bairro do Google, ao trocar de modo, de tema e de zoom', async () => {
    const esconde = () =>
      (setOptions.mock.lastCall![0].styles as google.maps.MapTypeStyle[]).some(
        (r) => r.featureType === 'administrative.locality' && r.elementType === 'labels',
      );
    const tema = async (nome: string) =>
      act(async () => {
        document.documentElement.dataset.theme = nome;
      });
    const aproximar = (novo: number) =>
      act(() => {
        zoom = novo;
        ampliou();
      });
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    // De longe os nomes de cidade ficam.
    expect(esconde()).toBe(false);
    aproximar(12);
    expect(esconde()).toBe(true);
    aproximar(11);
    expect(esconde()).toBe(false);
    aproximar(13);
    await tema('dark');
    expect(esconde()).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Mancha' }));
    expect(esconde()).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Pinos' }));
    expect(esconde()).toBe(false);
    await tema('light');
    expect(esconde()).toBe(false);
    expect([aberturas, mapas]).toEqual([1, 1]);
  });

  it.each([
    ['por cima do mapa', 'absolute', 166],
    ['abaixo do mapa', 'static', 0],
  ])('cartão %s: o escolhido fica no meio da área livre', async (_, posicao, desvio) => {
    const css = document.head.appendChild(document.createElement('style'));
    css.textContent = `.google-cartao { position: ${posicao} }`;
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      return (
        this.classList.contains('google-cartao') ? { left: 12, right: 332 } : { left: 0, right: 0 }
      ) as DOMRect;
    });
    const destino = (lat: number) => ({
      lat,
      lng: expect.closeTo(-40.31 - (desvio * 360) / (256 * 2 ** zoom), 9),
    });
    dados.ranking = [{ ...base, bairro: 'Centro' as string | null }] as typeof ranking;
    await abrirGoogle();
    const corretora = screen.getByRole('button', { name: /Alfa Fictícia/ });
    fireEvent.click(corretora);
    fireEvent.click(corretora);
    expect(panTo.mock.calls).toEqual([[destino(-20.31)], [destino(-20.31)]]);
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    const bairro = within(
      screen.getByRole('region', { name: 'Bairros de maior produção' }),
    ).getByRole('button', { name: /Centro/ });
    panTo.mockClear();
    fireEvent.click(bairro);
    fireEvent.click(bairro);
    expect(panTo.mock.calls).toEqual([[destino(-20.31)], [destino(-20.31)]]);
    css.remove();
  });

  it('escolher no ranking antes de o Google abrir mostra o mapa, e o pino vem depois', async () => {
    const rolar = vi.fn();
    Element.prototype.scrollIntoView = rolar;
    await abrir(pode);
    await waitFor(() => expect(scripts()).toHaveLength(1));
    rolar.mockClear(); // As abas da página também rolam ao abrir.
    fireEvent.click(screen.getByRole('button', { name: /Beta Fictícia/ }));
    expect(rolar).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /Alfa Fictícia/ }));
    expect(rolar.mock.contexts.at(-1)).toHaveClass('google-vista');
    expect(panTo).not.toHaveBeenCalled();
    await act(async () => responderScript());
    await waitFor(() => expect(panTo).toHaveBeenCalledWith({ lat: -20.31, lng: -40.31 }));
  });

  it('clicar de novo na corretora já selecionada leva o mapa até ela', async () => {
    await abrirGoogle();
    const linha = screen.getByRole('button', { name: /Alfa Fictícia/ });
    fireEvent.click(linha);
    expect(panTo).toHaveBeenCalledTimes(1);
    fireEvent.click(linha);
    expect(panTo).toHaveBeenCalledTimes(2);
    expect(linha).toHaveAttribute('aria-pressed', 'true');
  });

  const pinos = () => camada.props.at(-1)!.layers.find((l) => l.id === 'pinos')!;
  const tocar = (id: string) =>
    act(async () => {
      const { data, onClick } = pinos().props;
      onClick({ object: data.find((p) => p.itens.some((c) => c.id === id)) });
    });

  it('o grupo se abre ao clicar, e o pino mostra os dados sem mover o mapa', async () => {
    const endereco = 'Rua Fictícia, 10 · Centro';
    dados.ranking = [
      { ...base, endereco },
      { ...base, id: 'c3', nome: 'Gama Fictícia', lng: -40.312 },
      { ...base, id: 'c4', nome: 'Delta Fictícia', lat: -19.5, precisao: 5 },
    ];
    await abrirGoogle();
    expect(pinos().props.data.map((p) => p.itens.length)).toEqual([2]);
    await tocar('c1');
    expect(pinos().props.data.map((p) => p.itens.length)).toEqual([1, 1]);
    panTo.mockClear();
    await tocar('c1');
    expect(panTo).not.toHaveBeenCalled();
    const cartao = screen.getByRole('region', { name: 'Alfa Fictícia' });
    for (const texto of [endereco, 'R$ 1.234,56', /R\$ 1\.250,00/, '+12,0%', 'Equipe Azul'])
      expect(within(cartao).getByText(texto)).toBeVisible();
  });

  it('o mesmo prédio abre a lista com nome e produção', async () => {
    dados.ranking = [base, { ...base, id: 'c3', nome: 'Gama Fictícia', realizado: 90 }];
    await abrirGoogle();
    await tocar('c3');
    const lista = screen.getByRole('region', { name: '2 corretoras neste endereço' });
    expect(within(lista).getByRole('heading')).toHaveFocus();
    fireEvent.click(within(lista).getByRole('button', { name: /Gama Fictícia\s+R\$\s90,00/ }));
    const cartao = screen.getByRole('region', { name: 'Gama Fictícia' });
    expect(within(cartao).getByRole('heading')).toHaveFocus();
    expect(screen.queryByRole('region', { name: /neste endereço/ })).toBeNull();
  });

  it('a do trecho diz "número aproximado" no ranking, no cartão e na legenda, e tem pino', async () => {
    dados.ranking = [{ ...base, precisao: 3, trecho: true }];
    await abrirGoogle();
    expect(screen.getByText(/Pino vazado: número aproximado \(trecho da rua\)/)).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    fireEvent.click(screen.getByRole('button', { name: /Alfa Fictícia.*número aproximado/ }));
    expect(screen.getByRole('button', { name: 'Pinos' })).toHaveAttribute('aria-pressed', 'true');
    expect(panTo).toHaveBeenLastCalledWith({ lat: -20.31, lng: -40.31 });
    const cartao = screen.getByRole('region', { name: 'Alfa Fictícia, número aproximado' });
    expect(within(cartao).getByText('Pino vazado: número aproximado')).toBeVisible();
    const ficha = screen.getByRole('region', { name: 'Ficha de Alfa Fictícia, número aproximado' });
    expect(within(ficha).queryByText(/não tem pino/)).toBeNull();
  });

  it('o ranking leva ao pino com zoom de rua, mesmo saindo do calor', async () => {
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    fireEvent.click(screen.getByRole('button', { name: /Alfa Fictícia/ }));
    expect(screen.getByRole('button', { name: 'Pinos' })).toHaveAttribute('aria-pressed', 'true');
    expect(zoom).toBeGreaterThanOrEqual(17);
    expect(panTo).toHaveBeenLastCalledWith({ lat: -20.31, lng: -40.31 });
    panTo.mockClear();
    fireEvent.click(screen.getByRole('button', { name: /Beta Fictícia/ }));
    expect(panTo).not.toHaveBeenCalled();
  });

  it('tocar no calor e no painel mostra o bairro com valor, quantidade e as três maiores', async () => {
    const no = (id: string, realizado: number, mudancas = {}) => ({
      ...base,
      id,
      nome: `Corretora ${id}`,
      bairro: 'Praia do Canto',
      realizado,
      ...mudancas,
    });
    dados.ranking = [
      no('A', 400),
      no('B', 300, { precisao: 4 }),
      no('C', 200),
      no('D', 100),
      no('E', 50, { bairro: 'Laranjeiras', municipio: 'Serra', lat: -19.5 }),
      no('F', 9999, { bairro: null, precisao: 5 }),
    ];
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    await act(async () => clicarMapa({ latLng: { lat: () => -20.31, lng: () => -40.31 } }));
    const cartao = screen.getByRole('region', { name: 'Praia do Canto' });
    expect(cartao).toHaveTextContent(/R\$\s1\.000,00 · 4 corretoras/);
    expect(within(cartao).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^Corretora A/),
      expect.stringMatching(/^Corretora B/),
      expect.stringMatching(/^Corretora C/),
    ]);
    // Só no bairro, sem pino: não há para onde levar.
    expect(within(cartao).queryByRole('button', { name: /Corretora B/ })).toBeNull();
    await act(async () => clicarMapa({ latLng: { lat: () => -10, lng: () => -30 } }));
    expect(screen.queryByRole('region', { name: 'Praia do Canto' })).toBeNull();
    const painel = screen.getByRole('region', { name: 'Bairros de maior produção' });
    expect(within(painel).getAllByRole('button')).toHaveLength(2);
    const linha = within(painel).getByRole('button', { name: /Laranjeiras/ });
    fireEvent.click(linha);
    expect(panTo).toHaveBeenLastCalledWith({ lat: -19.5, lng: -40.31 });
    fireEvent.keyDown(screen.getByRole('region', { name: 'Laranjeiras' }), { key: 'Escape' });
    expect(linha).toHaveFocus();
    // O calor abre em Áreas por bairro; a Mancha é a outra opção.
    const camadas = () => camada.props.at(-1)!.layers.map((l) => l && l.id);
    expect(camadas()).toEqual([false, 'areas', 'nomes-areas']);
    fireEvent.click(screen.getByRole('button', { name: 'Mancha' }));
    expect(camadas()[0]).not.toBe(false);
  });

  it('escolher nas três maiores do bairro leva o foco ao cartão da corretora', async () => {
    dados.ranking = [{ ...base, bairro: 'Centro' as string | null }] as typeof ranking;
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    await act(async () => clicarMapa({ latLng: { lat: () => -20.31, lng: () => -40.31 } }));
    const bairro = screen.getByRole('region', { name: 'Centro' });
    fireEvent.click(within(bairro).getByRole('button', { name: /Alfa Fictícia/ }));
    const cartao = screen.getByRole('region', { name: 'Alfa Fictícia' });
    expect(within(cartao).getByRole('heading')).toHaveFocus();
  });

  it('a legenda usa o centro do mapa reaproveitado, mesmo sem ele avisar que parou', async () => {
    sossega = false;
    zoom = 17;
    centro = { lat: () => -20.31, lng: () => -40.31 };
    await abrirGoogle();
    fireEvent.click(screen.getByRole('button', { name: 'Calor' }));
    fireEvent.click(screen.getByRole('button', { name: 'Mancha' }));
    expect(screen.getByText(/cerca de/)).toHaveTextContent(/cerca de R\$\s1\smil/);
  });

  it('contador que não responde em 15 s vai para o 3D', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir('pendurado');
    await waitFor(() => expect(aberturas).toBe(1));
    await avancar(15_500);
    expect(screen.getByText(/contador de aberturas não respondeu/)).toBeVisible();
    expect(screen.getByText('Mapa 3D simulado')).toBeVisible();
    expect(scripts()).toHaveLength(0);
  });

  it('a nova tentativa reaproveita o contador em curso, e só conta outra se ele falhar', async () => {
    let responder: (resposta: Response) => void = () => {};
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir(new Promise<Response>((resolve) => (responder = resolve)));
    await waitFor(() => expect(aberturas).toBe(1));
    const tentar = () =>
      fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await avancar(15_500);
    tentar();
    expect(await screen.findByText('Abrindo o Google Maps…')).toBeVisible();
    await avancar(1_000);
    expect(aberturas).toBe(1);
    await act(async () => responder(new Response(null, { status: 500 })));
    await avancar(1_000);
    expect(screen.getByText(/contador de aberturas não respondeu/)).toBeVisible();
    tentar();
    await waitFor(() => expect(aberturas).toBe(2));
  });

  it('contador que responde depois do prazo vale para a nova tentativa', async () => {
    let responder: (resposta: Response) => void = () => {};
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir(new Promise<Response>((resolve) => (responder = resolve)));
    await waitFor(() => expect(aberturas).toBe(1));
    await avancar(15_500);
    await act(async () => responder(Response.json(pode)));
    await avancar(1_000);
    fireEvent.click(screen.getByRole('button', { name: 'Tentar o Google Maps' }));
    await waitFor(() => expect(scripts()).toHaveLength(1));
    expect(aberturas).toBe(1);
  });
});
