import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { EChartProps } from '../../components/producao/EChart';

vi.mock('../../components/producao/EChart', () => ({
  EChart: ({ ariaLabel, option }: EChartProps) => (
    <div role="img" aria-label={ariaLabel} data-series={JSON.stringify(option.series)} />
  ),
}));

function abrir(statusJustos = 200, comApolices = false) {
  const fetchMock = vi.fn(async (entrada: RequestInfo | URL) => {
    const url = new URL(String(entrada), window.location.origin);
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { 'Content-Type': 'application/json' },
    });
    if (url.pathname.endsWith('/auth/me')) {
      return json({ id: 'editor', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: 'gestor' });
    }
    if (url.pathname.endsWith('/alfa/meses')) {
      return statusJustos === 404 ? json({}, 404) : json([
        { competencia: '2026-01-01', premio_centavos: 12345, quantidade: 2, situacao_mes: 'ok', fechado: true,
          ...(comApolices && {
            apolices: { emitida_centavos: 13000, cancelada_centavos: 1000, liquida_centavos: 12000, cancelado_bp: 769 },
          }),
        },
        { competencia: '2026-02-01', premio_centavos: null, quantidade: null, situacao_mes: 'sem_detalhe', fechado: true,
          ...(comApolices && {
            apolices: { emitida_centavos: 0, cancelada_centavos: 0, liquida_centavos: 0, cancelado_bp: null },
          }),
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
  vi.unstubAllGlobals();
});

it('mostra a série da Justos com lacunas e o realizado Bradesco em blocos separados', async () => {
  const fetchMock = abrir();
  const justos = await screen.findByRole('region', { name: 'Justos — prêmio emitido' });
  const bradesco = await screen.findByRole('region', { name: 'Bradesco — realizado do grupo' });
  expect(await within(bradesco).findByText(/300,00/)).toBeInTheDocument();
  expect(within(bradesco).queryByText('Realizado no ano')).not.toBeInTheDocument();
  expect(within(bradesco).queryByText(/123,45/)).not.toBeInTheDocument();
  expect(within(justos).queryByText(/300,00/)).not.toBeInTheDocument();
  expect(within(justos).getByText(/123,45/)).toBeInTheDocument();
  expect(within(justos).getByText('fev/2026').closest('tr')).toHaveTextContent('faltando');
  expect(within(justos).getByText('fev/2026').closest('tr')).not.toHaveTextContent('0,00');
  expect(within(justos).getByText('mar/2026').closest('tr')).toHaveTextContent('0,00');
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
  const marco = (await screen.findByText('mar/2026')).closest('tr');
  expect(marco).toHaveTextContent(/70,00/);
  expect(marco).not.toHaveTextContent('%');
  expect(screen.getByRole('img', { name: /da Justos/ }))
    .toHaveAttribute('data-series', expect.stringContaining('"data":[12000,null,-7000]'));
  const grafico = screen.getByRole('img', { name: /apólices emitidas/i });
  const series = JSON.parse(grafico.getAttribute('data-series')!) as { name: string; data: unknown[] }[];
  expect(series.map((serie) => [serie.name, serie.data])).toEqual([
    ['Emitida (apólices)', [13000, null, 0]], ['Cancelada', [1000, null, 7000]], ['Líquida', [12000, null, -7000]],
  ]);
  expect(screen.getByText('Emitida (apólices)')).toBeInTheDocument();
  expect(screen.getByText('Ano até mar/2026').closest('tr')).toHaveTextContent(/200,00.*70,00.*130,00.*35,0%/);
  cleanup();
  abrir();
  await screen.findByText('mar/2026');
  expect(screen.queryByText('Cancelada')).not.toBeInTheDocument();
  expect(screen.queryByText('Ano até mar/2026')).not.toBeInTheDocument();
});

it('não consulta o Bradesco quando a corretora não está disponível na Justos', async () => {
  const fetchMock = abrir(404);
  expect(await screen.findByText('Corretora não encontrada')).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/producao/corretoras/alfa'))).toBe(false);
});
