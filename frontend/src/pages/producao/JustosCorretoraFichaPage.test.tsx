import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { EChartProps } from '../../components/producao/EChart';

vi.mock('../../components/producao/EChart', () => ({
  EChart: ({ ariaLabel, option }: EChartProps) => (
    <div role="img" aria-label={ariaLabel} data-series={JSON.stringify(option.series)} />
  ),
}));

const linhaCotacao = { corretor_id: 'alfa', nome: 'Alfa Seguros', cotacoes: 80 as number | null, emitidas: 10, conversao_bp: 1250 as number | null, lida_em: null };
const cotacoesLidas = {
  competencia: '2026-03-01', completo: true, producao_parcial: false as boolean | null, regra: 'regra', itens: [linhaCotacao],
  cotam_e_nao_vendem: [], sem_cotacao: [], sem_dado: [] as typeof linhaCotacao[],
  sem_ligacao: 0, tem_sem_ligacao: false, sem_cadastro: 0, pessoas_fisicas: 0,
};
const semLeitura = { ...linhaCotacao, cotacoes: null, conversao_bp: null };
const cotacoesVazias = { ...cotacoesLidas, completo: false, itens: [semLeitura], sem_dado: [semLeitura] };

const semApolices = { emitida_centavos: 0, cancelada_centavos: 0, liquida_centavos: 0, cancelado_bp: null as number | null };
let apolicesFev = semApolices;
let rankingFalha = false;

function abrir(statusJustos = 200, comApolices = false, cotacoes: typeof cotacoesLidas | null = cotacoesVazias, papel = 'gestor') {
  const fetchMock = vi.fn(async (entrada: RequestInfo | URL) => {
    const url = new URL(String(entrada), window.location.origin);
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { 'Content-Type': 'application/json' },
    });
    if (url.pathname.endsWith('/auth/me')) {
      return json({ id: 'editor', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    }
    if (url.pathname.endsWith('/alfa/meses')) {
      return statusJustos === 404 ? json({}, 404) : json([
        { competencia: '2026-01-01', premio_centavos: 12345, quantidade: 2, situacao_mes: 'ok', fechado: true,
          ...(comApolices && {
            apolices: { emitida_centavos: 13000, cancelada_centavos: 1000, liquida_centavos: 12000, cancelado_bp: 769 },
          }),
        },
        { competencia: '2026-02-01', premio_centavos: null, quantidade: null, situacao_mes: 'sem_detalhe', fechado: true,
          ...(comApolices && { apolices: apolicesFev }),
        },
        {
          competencia: '2026-03-01', premio_centavos: 0, quantidade: 0, situacao_mes: 'ok', fechado: false,
          ...(comApolices && {
            apolices: { emitida_centavos: 0, cancelada_centavos: 7000, liquida_centavos: -7000, cancelado_bp: null },
            apolices_ano: { emitida_centavos: 20000, cancelada_centavos: 7000, liquida_centavos: 13000, cancelado_bp: 3500 },
          }),
        },
      ]);
    }
    if (url.pathname.endsWith('/justos/cotacoes')) return cotacoes ? json(cotacoes) : json({}, 500);
    if (url.pathname.endsWith('/justos/corretoras')) {
      if (rankingFalha) return json({}, 500);
      return json({
        inicio: '2026-03-01', fim: '2026-03-01', competencias_sem_detalhe: [],
        itens: [
          { posicao: 1, corretor_id: 'beta', nome: 'Beta Seguros', premio_centavos: 900, quantidade: 2 },
          { posicao: 2, corretor_id: 'alfa', nome: 'Alfa Seguros', premio_centavos: 500, quantidade: 1 },
          { posicao: 3, corretor_id: 'gama', nome: 'Gama Seguros', premio_centavos: 0, quantidade: 0 },
        ],
      });
    }
    if (url.pathname.endsWith('/producao/evolucao')) {
      return json({ serie: [{ competencia: '2026-03-01', auto: 40, re: 5 }] });
    }
    if (url.pathname.endsWith('/producao/corretoras/alfa')) {
      return json({ nome: 'Alfa Seguros', referencia: '2026-04-01', kpis: { realizado_mes: 300, realizado_ano: null } });
    }
    return json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  window.history.replaceState(null, '', '/producao/justos/corretoras/alfa?competencia=2026-03-01&periodo=ano');
  render(<App />);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  apolicesFev = semApolices;
  rankingFalha = false;
  vi.unstubAllGlobals();
});

it('mostra a série da Justos com lacunas e o realizado Bradesco em blocos separados', async () => {
  const fetchMock = abrir();
  const justos = await screen.findByRole('region', { name: 'Prêmio emitido por mês' });
  const bradesco = await screen.findByRole('region', { name: 'Bradesco — realizado do grupo' });
  expect(await within(bradesco).findByText(/300,00/)).toBeInTheDocument();
  expect(within(bradesco).queryByText('Realizado no ano')).not.toBeInTheDocument();
  expect(within(bradesco).queryByText(/123,45/)).not.toBeInTheDocument();
  expect(within(justos).queryByText(/300,00/)).not.toBeInTheDocument();
  const tabela = screen.getByRole('region', { name: 'Mês a mês' });
  expect(within(tabela).getByText(/123,45/)).toBeInTheDocument();
  expect(within(tabela).getByText('fev/2026').closest('tr')).toHaveTextContent('sem dado');
  expect(within(tabela).getByText('fev/2026').closest('tr')).not.toHaveTextContent('0,00');
  expect(within(tabela).getByText('mar/2026').closest('tr')).toHaveTextContent('0,00');
  expect(within(justos).getByRole('img')).toHaveAttribute('data-series', expect.stringContaining('"data":[12345,null,0]'));
  expect(within(justos).getByRole('img')).not.toHaveAttribute('data-series', expect.stringContaining('Cancelada'));
  expect(await within(bradesco).findByRole('img', { name: /mar\/26: Auto .*40,00.*RE .*5,00/i })).toBeInTheDocument();
  expect(within(justos).queryByRole('img', { name: /Bradesco/ })).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: /voltar para corretoras/i })).toHaveAttribute(
    'href', '/producao/justos/corretoras?competencia=2026-03-01&periodo=ano',
  );
  expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/alfa/meses?competencia=2026-03-01'))).toBe(true);
});

it('mostra emitida, cancelada e líquida por mês e no ano só quando a API devolve', async () => {
  abrir(200, true);
  const marco = (await screen.findByRole('cell', { name: 'mar/2026' })).closest('tr');
  expect(marco).toHaveTextContent(/70,00/);
  expect(marco).not.toHaveTextContent('%');
  expect(screen.getByRole('img', { name: /da Justos/ }))
    .toHaveAttribute('data-series', expect.stringContaining('"data":[12000,null,-7000]'));
  const grafico = screen.getByRole('img', { name: /apólices emitidas/i });
  const series = JSON.parse(grafico.getAttribute('data-series')!) as { name: string; data: unknown[] }[];
  expect(series.map((serie) => [serie.name, serie.data])).toEqual([
    ['Emitida', [13000, null, 0]], ['Cancelada', [1000, null, 7000]], ['Líquida', [12000, null, -7000]],
  ]);
  expect(screen.getByRole('region', { name: 'Emitida, cancelada e líquida' })).toBeInTheDocument();
  // mês sem detalhe chega zerado da API: não é zero
  expect(within(screen.getByRole('cell', { name: 'fev/2026' }).closest('tr')!).getAllByText('sem dado')).toHaveLength(7);
  expect(screen.getByRole('cell', { name: 'fev/2026' }).closest('tr')).not.toHaveTextContent('0,00');
  expect(screen.getByText('Ano até mar/2026').closest('tr')).toHaveTextContent(/200,00.*70,00.*130,00.*35,0%/);
  cleanup();
  abrir();
  await screen.findByRole('cell', { name: 'mar/2026' });
  expect(screen.queryByText('Cancelada')).not.toBeInTheDocument();
  expect(screen.queryByText('Ano até mar/2026')).not.toBeInTheDocument();
});

it('não consulta o Bradesco quando a corretora não está disponível na Justos', async () => {
  const fetchMock = abrir(404);
  expect(await screen.findByText('Corretora não encontrada')).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/producao/corretoras/alfa'))).toBe(false);
});

const fato = async (nome: string | RegExp) => (await screen.findByText(nome)).closest('div')!;
async function temFato(nome: string | RegExp, texto: string | RegExp) {
  const bloco = await fato(nome);
  await waitFor(() => expect(bloco).toHaveTextContent(texto));
}

it('abre com posição, variação, líquida e conversão do mês, com uma só leitura de cotações', async () => {
  const fetchMock = abrir(200, true, cotacoesLidas);
  await temFato('Posição em mar/2026', '2º de 2');
  // fev/2026 está sem detalhe: não há com o que comparar
  await temFato(/^Variação/, 'sem dado');
  await temFato('Líquida em mar/2026', /-R\$.70.*emitida R\$.0, cancelada R\$.70/);
  await temFato('Conversão em mar/2026', /12,5%.*10 apólices ÷ 80 cotações/);
  const cotacoes = screen.getByRole('region', { name: 'Cotações em mar/2026' });
  expect(cotacoes).toHaveTextContent(/sobre o total de cotações/i);
  expect(fetchMock.mock.calls.filter(([url]) => String(url).includes('/justos/cotacoes'))).toHaveLength(1);
});

it('sem leitura de cotações escreve sem dado, nunca zero', async () => {
  abrir();
  const conversao = await fato('Conversão em mar/2026');
  await screen.findByText(/esta corretora está sem leitura/);
  expect(conversao).toHaveTextContent(/^Conversão em mar\/2026sem dado$/);
});

it('segue útil quando a rota de cotações falha', async () => {
  abrir(200, true, null);
  expect(await screen.findByText('Não foi possível carregar as cotações.')).toBeInTheDocument();
  await temFato('Posição em mar/2026', '2º de 2');
});

it('troca a competência na própria ficha', async () => {
  abrir();
  fireEvent.change(await screen.findByRole('combobox', { name: 'Competência' }), { target: { value: '2026-02-01' } });
  expect(window.location.pathname + window.location.search)
    .toBe('/producao/justos/corretoras/alfa?competencia=2026-02-01&periodo=ano');
});

it('para o comercial a posição é a da própria carteira', async () => {
  abrir(200, false, cotacoesLidas, 'comercial');
  await temFato('Posição em mar/2026', 'na sua carteira');
});

it('avisa e deixa repetir quando a posição no ranking falha', async () => {
  rankingFalha = true;
  abrir(200, true, cotacoesLidas);
  const aviso = (await screen.findByText('Não foi possível carregar a posição no ranking.')).closest('div')!;
  await temFato('Posição em mar/2026', 'sem dado');
  rankingFalha = false;
  fireEvent.click(within(aviso).getByRole('button', { name: 'Tentar novamente' }));
  await temFato('Posição em mar/2026', '2º de 2');
  expect(screen.queryByText('Não foi possível carregar a posição no ranking.')).not.toBeInTheDocument();
});

it.each([
  ['com apólices lidas', { emitida_centavos: 9000, cancelada_centavos: 1000, liquida_centavos: 8000, cancelado_bp: 1111 }, /R\$.80.*emitida R\$.90, cancelada R\$.10/, false],
  ['com tudo zerado', semApolices, 'sem dado', true],
] as const)('mês sem detalhe %s: topo e nota do gráfico dizem o mesmo', async (_caso, apolices, liquida, faltando) => {
  apolicesFev = apolices;
  abrir(200, true, cotacoesLidas);
  fireEvent.change(await screen.findByRole('combobox', { name: 'Competência' }), { target: { value: '2026-02-01' } });
  await temFato('Líquida em fev/2026', liquida);
  expect(screen.queryAllByText(/^Sem dado em fev/)).toHaveLength(faltando ? 1 : 0);
});
