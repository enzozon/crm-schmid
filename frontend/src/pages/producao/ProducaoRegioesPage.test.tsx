import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { Apresentacao } from '../../components/producao/mapa/Apresentacao';
import { nomePng } from '../../components/producao/mapa/png';
import type { RegioesProducao } from '../../api/producao';
import { COMERCIAL_ME, GESTOR_ME, REFERENCIAS_ATIVAS } from '../../test/fixtures/producaoFixtures';

const responsavel = {
  id: 'r1',
  nome: 'Equipe Azul',
  realizado: 1500,
  n_corretores: 3,
  cor: '#338ced',
};
const corretor = {
  id: 'c1',
  nome: 'Alfa Fictícia',
  municipio: 'Vitória',
  codigo_ibge: null,
  microrregiao: 'Metropolitana',
  intermediaria: 'Vitória',
  lat: null,
  lng: null,
  responsavel_id: 'r1',
  responsavel_nome: responsavel.nome,
  cor: responsavel.cor,
  realizado: 1000,
  objetivo: 1250,
  pct_real_obj: 80,
  cresc: 12,
  alerta: null,
};
const corretores = [
  corretor,
  {
    ...corretor,
    id: 'c2',
    nome: 'Beta Fictícia',
    realizado: 500,
    cresc: -4,
    alerta: 'queda' as const,
  },
  {
    ...corretor,
    id: 'c3',
    nome: 'Gama Fictícia',
    realizado: 0,
    cresc: null,
    alerta: 'sem_producao' as const,
  },
];
const corretora = {
  id: 'c1',
  nome: 'Alfa Fictícia',
  responsavel_id: 'r1',
  responsavel_nome: responsavel.nome,
  municipio: 'Vitória',
  grupo: 'regiao' as const,
  regiao: 'Metropolitana',
  realizado: 1000,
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
  endereco: null,
  bairro: null,
  falta: null,
};
const ranking: RegioesProducao['ranking'] = [
  corretora,
  {
    ...corretora,
    id: 'c2',
    nome: 'Beta Fictícia',
    realizado: 500,
    posicao_geral: 2,
    posicao_regiao: 2,
    precisao: 4,
  },
  {
    ...corretora,
    id: 'c4',
    nome: 'Delta Fictícia',
    grupo: 'fora_es',
    regiao: null,
    realizado: 300,
    posicao_geral: 3,
    posicao_regiao: null,
    lat: null,
    lng: null,
    precisao: null,
  },
  {
    ...corretora,
    id: 'c5',
    nome: 'Épsilon Fictícia',
    grupo: 'sem_localizacao',
    regiao: null,
    realizado: null,
    objetivo: null,
    pct_real_obj: null,
    cresc: null,
    posicao_geral: null,
    posicao_regiao: null,
    lat: null,
    lng: null,
    precisao: null,
  },
];
const dados: RegioesProducao = {
  referencia: '2026-11-25',
  periodo: 'mes',
  produto: null,
  divisao: 'micro',
  escopo: 'grupo',
  kpis: {
    total: { valor: 1499.45, fonte: 'mapa_pdf' },
    variacao_mes_anterior: 5,
    corretores_ativos: 2,
    regiao_lider: 'Metropolitana',
    cresc_total: 8,
    cobertura_cresc: null,
  },
  regioes: [
    {
      codigo: 'metropolitana',
      nome: 'Metropolitana',
      realizado: 1500,
      objetivo: 1250,
      pct_real_obj: 80,
      objetivo_cobertura: 0.67,
      cresc: 8,
      cobertura_cresc: { com_base: 2, total: 3 },
      n_corretores: 3,
      por_responsavel: [{ ...responsavel, responsavel_id: 'r1' }],
      top: corretores,
    },
  ],
  corretores,
  ranking,
  responsaveis: [responsavel],
  faixas: {
    fora_es: { realizado: 0, n_corretores: 0 },
    sem_localizacao: {
      nao_vinculado: 0,
      sem_municipio: 0,
      n_corretores: 0,
      cidades_nao_reconhecidas: [],
    },
    diferenca_nao_discriminada: -0.55,
  },
};

function abrir(
  resposta = dados,
  usuario: typeof GESTOR_ME | typeof COMERCIAL_ME = GESTOR_ME,
  falhas = 0,
  planilha?: Blob,
) {
  window.history.replaceState(null, '', '/producao/bradesco/regioes');
  const consultas: URL[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = new URL(String(input), window.location.origin);
    if (url.pathname.endsWith('/auth/me')) return Response.json(usuario);
    if (url.pathname.endsWith('/producao/referencias')) return Response.json(REFERENCIAS_ATIVAS);
    if (url.pathname.endsWith('/producao/regioes.xlsx')) {
      consultas.push(url);
      return planilha ? new Response(planilha) : new Response(null, { status: 500 });
    }
    if (url.pathname.endsWith('/producao/regioes')) {
      consultas.push(url);
      if (consultas.length <= falhas) return new Response(null, { status: 500 });
      if (url.searchParams.get('divisao') === 'intermediaria') {
        return Response.json({
          ...resposta,
          divisao: 'intermediaria',
          regioes: resposta.regioes.map((r) => ({
            ...r,
            nome: 'Vitória',
            codigo: 'vitoria',
          })),
        });
      }
      return Response.json(resposta);
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return consultas;
}

describe('Produção por região', () => {
  afterEach(() => vi.restoreAllMocks());

  it('renderiza KPIs e regiões e expande o ranking', async () => {
    abrir();
    // Separa a carga lazy da rota da animação dos indicadores.
    await screen.findByRole('heading', { name: 'Regiões do Espírito Santo' }, { timeout: 15000 });
    const painel = await screen.findByRole('region', { name: 'Indicadores principais' });
    expect(await within(painel).findByText('R$ 1.499,45')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Regiões' })).toHaveAttribute('aria-current', 'page');
    const faixas = screen.getByRole('region', { name: 'Valores fora das regiões' });
    expect(within(faixas).getByText('-R$ 0,55')).toBeVisible();
    const botao = screen.getByRole('button', { name: /Vitória/ });
    expect(screen.getByRole('rowheader', { name: /Vitória/ })).toHaveAttribute('scope', 'row');
    expect(botao).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(botao);
    expect(within(screen.getByRole('table')).getByText('Alfa Fictícia')).toBeVisible();
  });

  it('inicia afastado e só consulta cada divisão uma vez por filtro', async () => {
    const consultas = abrir();
    await screen.findByRole('button', { name: /Vitória/ });
    expect(consultas).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: /10 microrregiões/ }));
    expect(await screen.findByRole('button', { name: /^Metropolitana/ })).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: /Regiões intermediárias/ }));
    expect(await screen.findByRole('button', { name: /Vitória/ })).toBeVisible();
    expect(consultas).toHaveLength(2);
  });

  it('ignora a divisão anterior se a consulta lenta chega após nova escolha', async () => {
    const consultas = abrir();
    await screen.findByRole('button', { name: /Vitória/ });
    let resolver!: (resposta: Response) => void;
    const lenta = new Promise<Response>((resolve) => {
      resolver = resolve;
    });
    vi.mocked(globalThis.fetch).mockReturnValueOnce(lenta);
    fireEvent.click(screen.getByRole('button', { name: /10 microrregiões/ }));
    fireEvent.click(screen.getByRole('button', { name: /Regiões intermediárias/ }));
    await act(async () => {
      resolver(Response.json(dados));
    });
    expect(screen.getByRole('button', { name: /Vitória/ })).toBeVisible();
    expect(consultas).toHaveLength(1);
  });

  it('mantém a tabela acessível sem WebGL', async () => {
    abrir();
    expect(await screen.findByText(/Mapa indisponível/)).toBeVisible();
    expect(screen.getByRole('table')).toBeVisible();
  });

  it('comercial não vê diferença nem acesso a não vinculados', async () => {
    abrir({ ...dados, escopo: 'carteira' }, COMERCIAL_ME);
    await screen.findByRole('heading', { name: 'Sem localização' });
    expect(screen.queryByText(/Diferença não discriminada/)).toBeNull();
    expect(screen.queryByRole('link', { name: /vinculad/i })).toBeNull();
  });

  it('comercial vê só a posição, sem total de corretoras nem vizinhas', async () => {
    abrir(
      {
        ...dados,
        escopo: 'carteira',
        ranking: [{ ...corretora, posicao_geral: 7 }],
      },
      COMERCIAL_ME,
    );
    const lista = await screen.findByRole('region', {
      name: 'Ranking de corretoras',
    });
    expect(within(lista).getAllByRole('listitem')).toHaveLength(1);
    expect(lista).toHaveTextContent('7º');
    expect(lista).not.toHaveTextContent(/7º de|\d+ corretoras/);
  });

  it('indica cobertura de crescimento e objetivo parcial', async () => {
    abrir();
    expect(await screen.findByText('(2 de 3 corretores)')).toBeVisible();
    expect(screen.getByText(/parcial/i)).toBeVisible();
    const painel = screen.getByRole('region', {
      name: 'Indicadores principais',
    });
    expect(within(painel).getByText('Versus ano anterior')).toBeVisible();
  });

  it('mostra alertas e pesquisa fora deles sem repetir a consulta nem enviar nomes', async () => {
    const consultas = abrir();
    expect(await screen.findByText('Sem produção')).toBeVisible();
    expect(screen.getByText(/Em queda -4,0%/)).toBeVisible();
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'alfa ficticia' },
    });
    const lista = screen.getByRole('region', { name: 'Ranking de corretoras' });
    expect(within(lista).getByText('Alfa Fictícia')).toBeVisible();
    expect(within(lista).queryByText('Beta Fictícia')).toBeNull();
    expect(consultas).toHaveLength(1);
  });

  it('ranking filtra por região, abre a ficha e devolve o foco ao fechar', async () => {
    abrir();
    const lista = await screen.findByRole('region', {
      name: 'Ranking de corretoras',
    });
    const filtro = within(lista).getByLabelText('Região do ranking');
    fireEvent.change(filtro, { target: { value: 'fora_es' } });
    expect(within(lista).getAllByRole('listitem')).toHaveLength(1);
    expect(within(lista).getByText('Delta Fictícia')).toBeVisible();
    fireEvent.change(filtro, { target: { value: '' } });
    const linha = within(lista).getByRole('button', { name: /Beta Fictícia/ });
    expect(linha).toHaveTextContent('2º em Metropolitana');
    fireEvent.click(linha);
    const ficha = screen.getByRole('region', {
      name: 'Ficha de Beta Fictícia',
    });
    expect(within(ficha).getByRole('heading')).toHaveFocus();
    expect(within(ficha).getByText(/Sem endereço exato: não tem pino no mapa/)).toBeVisible();
    fireEvent.keyDown(ficha, { key: 'Escape' });
    expect(screen.queryByRole('region', { name: /Ficha de/ })).toBeNull();
    expect(linha).toHaveFocus();
    fireEvent.click(within(lista).getByRole('button', { name: /Épsilon/ }));
    expect(screen.getByText(/não tem pino no mapa. Falta a cidade/)).toBeVisible();
  });

  it('a soma do ranking com as faixas bate com o total oficial', async () => {
    const total = ranking.reduce((s, c) => s + (c.realizado ?? 0), 0);
    abrir({
      ...dados,
      kpis: { ...dados.kpis, total: { valor: total, fonte: 'mapa_pdf' } },
    });
    const lista = await screen.findByRole('region', {
      name: 'Ranking de corretoras',
    });
    const soma = within(lista)
      .getAllByRole('listitem')
      .reduce((s, li) => {
        const v = /R\$\s([\d.]+,\d{2})/.exec(li.textContent ?? '')?.[1];
        return s + (v ? Number(v.replace(/\./g, '').replace(',', '.')) : 0);
      }, 0);
    expect(soma).toBe(1800);
    expect(soma).toBe(total);
  });

  it('pinos, lista sem endereço e Fora do ES somam o total mostrado da Visão Geral', async () => {
    abrir({
      ...dados,
      kpis: { ...dados.kpis, total: { valor: 1799.45, fonte: 'mapa_pdf' } },
    });
    const lista = await screen.findByRole('region', { name: 'Sem endereço exato' });
    expect(within(lista).getByRole('heading')).toHaveTextContent('Sem endereço exato (2)');
    expect(within(lista).getByRole('link', { name: /Beta Fictícia/, hidden: true })).toHaveAttribute(
      'href',
      '/corretores/c2',
    );
    const valores = [...lista.querySelectorAll('dd')].map((dd) =>
      Number(dd.textContent!.replace(/[^\d,-]/g, '').replace(',', '.')),
    );
    expect(valores).toEqual([1000, 500, 300, -0.55, 1799.45]);
    expect(valores.slice(0, -1).reduce((s, v) => s + v, 0)).toBeCloseTo(valores.at(-1)!, 2);
  });

  it('recupera de erro na consulta com nova tentativa', async () => {
    abrir(dados, GESTOR_ME, 1);
    fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByRole('button', { name: /Vitória/ })).toBeVisible();
  });

  it('exporta a referência e os filtros atuais sem a busca local e avisa se o download falhar', async () => {
    const consultas = abrir();
    await screen.findByRole('heading', { name: 'Sem localização' });
    fireEvent.change(screen.getByLabelText('Produto'), {
      target: { value: 'auto' },
    });
    await screen.findByRole('heading', { name: 'Sem localização' });
    fireEvent.change(screen.getByLabelText('Responsável'), {
      target: { value: 'r1' },
    });
    await screen.findByRole('heading', { name: 'Sem localização' });
    fireEvent.click(screen.getByRole('button', { name: 'Acumulado do ano' }));
    await screen.findByRole('heading', { name: 'Sem localização' });
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'Alfa' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Baixar planilha' }));
    expect(await screen.findByText('Não foi possível baixar a planilha.')).toBeVisible();
    const arquivo = consultas.at(-1)!;
    expect(arquivo.pathname).toBe('/producao/regioes.xlsx');
    expect(Object.fromEntries(arquivo.searchParams)).toEqual({
      periodo: 'ano',
      referencia: '2026-11-25',
      divisao: 'intermediaria',
      produto: 'auto',
      responsavel_id: 'r1',
    });
  });

  it('mantém a região expandida sem consultar novamente ao clicar nos filtros ativos', async () => {
    const consultas = abrir();
    fireEvent.click(await screen.findByRole('button', { name: /Vitória/ }));
    for (const name of ['Mês', '4 Regiões intermediárias']) {
      fireEvent.click(screen.getByRole('button', { name }));
      expect(consultas).toHaveLength(1);
      expect(screen.getByRole('button', { name: /Vitória/ })).toHaveAttribute(
        'aria-expanded',
        'true',
      );
    }
  });

  it('mostra a cobertura calculada no KPI de crescimento', async () => {
    abrir({
      ...dados,
      kpis: { ...dados.kpis, cobertura_cresc: { com_base: 2, total: 3 } },
    });
    const painel = await screen.findByRole('region', {
      name: 'Indicadores principais',
    });
    expect(within(painel).getByText(/2 de 3 corretores/)).toBeVisible();
  });

  const zerada = {
    codigo: 'metropolitana',
    nome: 'Metropolitana',
    realizado: 0,
    objetivo: null,
    pct_real_obj: null,
    objetivo_cobertura: 0,
    cresc: null,
    cobertura_cresc: { com_base: 0, total: 0 },
    n_corretores: 0,
    por_responsavel: [],
    top: [],
  };

  it('distingue objetivo ausente de parcial e mantém traços nos valores nulos', async () => {
    abrir({
      ...dados,
      kpis: {
        ...dados.kpis,
        cresc_total: null,
        variacao_mes_anterior: null,
        regiao_lider: null,
      },
      regioes: [zerada],
    });
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText('Sem objetivo comparável')).toBeVisible();
    expect(screen.queryByText(/parcial/i)).toBeNull();
    expect(within(tabela).getAllByText('—')).toHaveLength(3);
    const painel = screen.getByRole('region', {
      name: 'Indicadores principais',
    });
    expect(within(painel).getAllByText('—')).toHaveLength(3);
  });

  it('desabilita a planilha sem produção mesmo com referência e regiões zeradas', async () => {
    abrir({
      ...dados,
      kpis: { ...dados.kpis, total: null },
      regioes: [zerada],
      corretores: [],
      responsaveis: [],
    });
    expect(await screen.findByText('Sem produção nesta referência')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Baixar planilha' })).toBeDisabled();
  });

  it('baixa a planilha com a referência e volta a habilitar o botão', async () => {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:planilha');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    let nomeArquivo = '';
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      nomeArquivo = this.download;
    });
    abrir(dados, GESTOR_ME, 0, new Blob(['teste']));
    await screen.findByRole('heading', { name: 'Sem localização' });
    fireEvent.click(screen.getByRole('button', { name: 'Baixar planilha' }));
    expect(await screen.findByRole('button', { name: 'Baixar planilha' })).toBeEnabled();
    expect(nomeArquivo).toBe('producao-regioes-2026-11-25-mes.xlsx');
  });
});

describe('Apresentação da produção', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function apresentar(reduzir = false) {
    vi.useFakeTimers();
    vi.stubGlobal('matchMedia', () => ({
      matches: reduzir,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    const regiao = dados.regioes[0]!;
    const regioes = [
      { ...regiao, nome: 'Caparaó', codigo: 'caparao', realizado: 100 },
      { ...regiao, nome: 'Nordeste', codigo: 'nordeste', realizado: 0 },
      {
        ...regiao,
        top: [...corretores, { ...corretor, id: 'c4', nome: 'Quarta' }],
      },
    ];
    const tela = render(
      <Apresentacao dados={{ ...dados, regioes }} mapa={() => <span>Mapa simulado</span>} />,
    );
    const abrir = screen.getByText('Apresentar');
    fireEvent.click(abrir);
    const dialogo = screen.getByRole('dialog', { name: /Produção Bradesco/ });
    const atual = () => dialogo.querySelector('[aria-live="polite"]')!.textContent;
    return { ...tela, abrir, dialogo, atual };
  }

  it('percorre estado e regiões com produção, em ordem, e termina no estado', () => {
    const { atual } = apresentar();
    const avancar = () => act(() => vi.advanceTimersByTime(8000));
    fireEvent.click(screen.getByText('Iniciar'));
    expect(atual()).toContain('Espírito Santo');
    avancar();
    expect(atual()).toContain('Metropolitana');
    expect(screen.getByText(/2 de 3/)).toBeVisible();
    expect(screen.getByText(/parcial/)).toBeVisible();
    expect(screen.getByText('Gama Fictícia')).toBeVisible();
    expect(screen.queryByText('Quarta')).toBeNull();
    avancar();
    expect(atual()).toContain('Caparaó');
    avancar();
    expect(atual()).toContain('Espírito Santo');
    expect(screen.getByText('Iniciar')).toBeEnabled();
  });

  it.each([false, true])(
    'preserva a ação nativa de Espaço nos botões com movimento reduzido = %s',
    (reduzir) => {
      const { dialogo } = apresentar(reduzir);
      for (const botao of within(dialogo).getAllByRole('button')) {
        if (botao.matches(':disabled')) continue;
        botao.focus();
        expect(fireEvent.keyDown(botao, { key: ' ' })).toBe(true);
      }
      expect(screen.getByText('Iniciar')).toBeVisible();
    },
  );

  it('pausa ao clicar no mapa ou ocultar a aba e limpa o temporizador', () => {
    const { unmount, dialogo, atual } = apresentar();
    fireEvent.keyDown(within(dialogo).getByText('Mapa simulado'), { key: ' ' });
    expect(screen.getByText('Pausar')).toBeEnabled();
    fireEvent.click(screen.getByText('Mapa simulado'));
    expect(screen.getByText('Iniciar')).toBeEnabled();
    fireEvent.click(screen.getByText('Iniciar'));
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    fireEvent(document, new Event('visibilitychange'));
    expect(screen.getByText('Iniciar')).toBeEnabled();
    act(() => vi.advanceTimersByTime(16000));
    expect(atual()).toContain('Espírito Santo');
    vi.restoreAllMocks();
    fireEvent.click(screen.getByText('Iniciar'));
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('mantém a troca manual com movimento reduzido e devolve o foco', () => {
    const { abrir, dialogo, atual } = apresentar(true);
    expect(screen.getByText('Iniciar')).toBeDisabled();
    fireEvent.keyDown(within(dialogo).getByText('Sair'), { key: 'ArrowRight' });
    expect(atual()).toContain('Metropolitana');
    fireEvent.keyDown(within(dialogo).getByText('Mapa simulado'), { key: ' ' });
    act(() => vi.advanceTimersByTime(10000));
    expect(atual()).toContain('Metropolitana');
    fireEvent.click(screen.getByText('Anterior'));
    expect(atual()).toContain('Espírito Santo');
    fireEvent.keyDown(within(dialogo).getByText('Sair'), { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(abrir).toHaveFocus();
  });

  it('mantém Tab no diálogo e espera a saída da tela cheia antes de restaurar o foco', async () => {
    const { abrir, dialogo } = apresentar();
    const sair = within(dialogo).getByText('Sair');
    fireEvent.keyDown(sair, { key: 'Tab', shiftKey: true });
    const ultimo = within(dialogo).getByText('Próxima');
    expect(ultimo).toHaveFocus();
    fireEvent.keyDown(ultimo, { key: 'Tab' });
    expect(sair).toHaveFocus();
    let concluir!: () => void;
    const fim = new Promise<void>((resolve) => {
      concluir = resolve;
    });
    Object.defineProperty(document, 'fullscreenElement', {
      configurable: true,
      value: dialogo.firstElementChild,
    });
    Object.defineProperty(document, 'exitFullscreen', {
      configurable: true,
      value: () => fim,
    });
    try {
      fireEvent.click(sair);
      expect(abrir).not.toHaveFocus();
      await act(async () => concluir());
      expect(abrir).toHaveFocus();
    } finally {
      Reflect.deleteProperty(document, 'fullscreenElement');
      Reflect.deleteProperty(document, 'exitFullscreen');
    }
  });

  it('nomeia o PNG só pela referência e período', () => {
    expect(nomePng(dados)).toBe('producao-regioes-2026-11-25-mes.png');
  });
});
