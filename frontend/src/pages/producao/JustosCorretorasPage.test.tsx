import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { RankingJustos } from '../../api/justos';
import { JustosNaoVinculadas } from '../../components/producao/justos/JustosRanking';

const ranking: RankingJustos = {
  inicio: '2026-02-01', fim: '2026-02-01', atualizado_em: null,
  competencias_sem_detalhe: [], comissao_visivel: false, comissao_vazia: [],
  total_centavos: 60000, total_quantidade: 6, fechado: true,
  mes_atual: '2026-02-01', mes_base: '2026-01-01',
  itens: [
    { posicao: 1, corretor_id: 'alfa', nome: 'Álfa Seguros', premio_centavos: 20000, quantidade: 2, participacao_bp: 3333, situacao: 'cresceu', variacao_bp: 1500 },
    { posicao: 2, corretor_id: 'beta', nome: 'Beta Seguros', premio_centavos: 15000, quantidade: 1, participacao_bp: null },
  ],
  insights: [{ regra: 'a', texto: '01/2026 a 02/2026: maior alta, Álfa Seguros (R$ 30,00).' }],
  sem_producao: [{ corretor_id: 'gama', nome: 'Gama Seguros' }],
};

function abrir({ comercial = false, dados = ranking }: { comercial?: boolean; dados?: RankingJustos } = {}) {
  const fetchMock = vi.fn(async (entrada: RequestInfo | URL) => {
    const url = new URL(String(entrada), window.location.origin);
    const json = (body: unknown) => new Response(JSON.stringify(body), {
      headers: { 'Content-Type': 'application/json' },
    });
    if (url.pathname.endsWith('/auth/me')) {
      return json({ id: 'teste', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: comercial ? 'comercial' : 'gestor' });
    }
    if (url.pathname.endsWith('/justos/corretoras/nao-vinculadas')) {
      return json({ ...dados, itens: [{ documento: null, premio_centavos: 25000, quantidade: 3 }] });
    }
    if (url.pathname.endsWith('/justos/corretoras')) return json(dados);
    return json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  window.history.replaceState(null, '', '/producao/justos/corretoras?competencia=2026-02-01&periodo=mes');
  render(<App />);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('ranking de corretoras Justos', () => {
  it('mostra a ordem, os valores e a participação da API e preserva a posição na busca', async () => {
    abrir();
    const tabela = await screen.findByRole('table', { name: 'Ranking de corretoras da Justos' });
    const linhas = within(tabela).getAllByRole('row');
    expect(linhas[1]).toHaveTextContent(/1º.*Álfa Seguros.*200,00.*33,3%.*Cresceu.*15,0%/);
    expect(linhas[2]).toHaveTextContent(/2º.*Beta Seguros/);
    expect(within(linhas[2]!).queryByText(/0,0%/)).not.toBeInTheDocument();
    expect(screen.getByText('pessoa física')).toBeInTheDocument();
    expect(screen.getByText('Gama Seguros')).toBeInTheDocument();
    expect(screen.getByText(/maior alta/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alfa' } });
    expect(within(tabela).getAllByRole('row')).toHaveLength(2);
    expect(within(tabela).getByRole('link', { name: 'Álfa Seguros' })).toHaveAttribute(
      'href', '/producao/justos/corretoras/alfa?competencia=2026-02-01&periodo=mes',
    );
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'fantasia inexistente' } });
    expect(screen.getByText('Nenhuma corretora encontrada')).toBeInTheDocument();
  });

  it('dá título ao insight, mantém a frase e mostra nome comprido inteiro', async () => {
    const nome = 'Corretora de Seguros e Planejamento Patrimonial Fictícia do Vale Ltda';
    abrir({ dados: { ...ranking, itens: [{ ...ranking.itens[0]!, nome }] } });
    expect(await screen.findByRole('link', { name: nome })).toBeInTheDocument();
    const cartao = screen.getByRole('heading', { name: 'Maior alta e maior queda' }).closest('li');
    expect(cartao).toHaveTextContent(ranking.insights![0]!.texto);
  });

  const comApolices: RankingJustos = {
    ...ranking,
    itens: ranking.itens.map((item, i) => ({
      ...item,
      apolices: i === 0
        ? { emitida_centavos: 21000, cancelada_centavos: 5250, liquida_centavos: 15750, cancelado_bp: 2500 }
        : { emitida_centavos: 0, cancelada_centavos: 1100, liquida_centavos: -1100, cancelado_bp: null },
    })),
    apolices_sem_corretora: { emitida_centavos: 9000, cancelada_centavos: 0, liquida_centavos: 9000, cancelado_bp: 0 },
    apolices_total: { emitida_centavos: 30000, cancelada_centavos: 6350, liquida_centavos: 23650, cancelado_bp: 2117 },
    insights: [{ regra: 'f', texto: 'Cancelamento acima da média' }, { regra: 'g', texto: 'o cancelamento aumentou' }],
  };

  it('mostra emitida, cancelada, líquida e percentual, com a linha sem corretora fechando a soma', async () => {
    abrir({ dados: comApolices });
    const tabela = await screen.findByRole('table', { name: 'Ranking de corretoras da Justos' });
    const linhas = within(tabela).getAllByRole('row');
    expect(linhas).toHaveLength(5);
    expect(linhas[1]).toHaveTextContent(/200,00.*210,00.*52,50.*157,50.*25,0%/);
    // emitida zero: valor sem percentual
    expect(linhas[2]).toHaveTextContent(/11,00/);
    expect(linhas[2]).not.toHaveTextContent('%');
    expect(linhas[3]).toHaveTextContent(/Sem corretora.*90,00.*0,00.*90,00/);
    expect(linhas[4]).toHaveTextContent(/Total das apólices.*300,00.*63,50.*236,50.*21,2%/);
    const colunas = (linha: HTMLElement) => [...(linha as HTMLTableRowElement).cells].reduce((n, c) => n + c.colSpan, 0);
    for (const linha of linhas) expect(colunas(linha)).toBe(colunas(linhas[0]!));
    expect(screen.getByText('Cancelamento acima da média')).toBeInTheDocument();
    expect(screen.getByText('o cancelamento aumentou')).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alfa' } });
    expect(screen.queryByText('Sem corretora')).not.toBeInTheDocument();
  });

  it('mostra a soma sem corretora mesmo sem nenhuma corretora no ranking', async () => {
    abrir({ dados: { ...comApolices, itens: [] } });
    expect(await screen.findByText('Sem corretora')).toBeInTheDocument();
    expect(screen.queryByText('Nenhuma corretora no ranking')).not.toBeInTheDocument();
  });

  it('não mostra prêmio zero inventado no mês sem detalhe', async () => {
    abrir({ dados: { ...comApolices, competencias_sem_detalhe: ['2026-02-01'] } });
    const linha = (await screen.findByText('Álfa Seguros')).closest('tr');
    expect(linha).not.toHaveTextContent('200,00');
    expect(linha).toHaveTextContent('210,00');
  });

  it.each([['sem os valores na resposta', false, ranking], ['para o comercial', true, comApolices]])(
    'não mostra as colunas de cancelamento %s', async (_, comercial, dados) => {
      abrir({ comercial, dados });
      await screen.findByText('Álfa Seguros');
      for (const texto of ['Emitida', 'Cancelada', 'Líquida', '% cancelado', 'Sem corretora', 'Cancelamento acima da média']) {
        expect(screen.queryByText(texto)).not.toBeInTheDocument();
      }
    },
  );

  it('avisa sobre a competência faltante no ano e omite situação e insights', async () => {
    const fetchMock = abrir({ dados: { ...ranking, competencias_sem_detalhe: ['2026-01-01'] } });
    fireEvent.change(await screen.findByRole('combobox', { name: 'Período' }), { target: { value: 'ano' } });
    expect(await screen.findByText('ano incompleto: faltam jan/2026')).toBeInTheDocument();
    expect(screen.queryByText('Situação')).not.toBeInTheDocument();
    expect(screen.queryByText('Insights')).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('competencia=2026-02-01&periodo=ano'))).toBe(true);
  });

  it('explica o estado vazio no mês que está faltando', async () => {
    abrir({ dados: { ...ranking, itens: [], competencias_sem_detalhe: ['2026-02-01'] } });
    expect(await screen.findByText('fev/2026 faltando')).toBeInTheDocument();
    expect(screen.getByText('O detalhamento da competência selecionada está faltando.')).toBeInTheDocument();
  });

  it('ressalva a lista sem produção com mês faltante fora do período consultado', async () => {
    abrir({ comercial: true, dados: { ...ranking, sem_producao_meses_faltantes: ['2026-01-01'] } });
    expect(await screen.findByText('Nos meses com detalhe (faltam jan/2026).')).toBeInTheDocument();
    expect(screen.queryByText('jan/2026 faltando')).not.toBeInTheDocument();
  });

  it('não diz que faltou registro de não vinculadas quando o mês está sem detalhe', async () => {
    render(<JustosNaoVinculadas dados={{ ...ranking, itens: [], competencias_sem_detalhe: ['2026-02-01'] }} />);
    expect(screen.getByText('Nenhum registro nos meses com detalhe (fev/2026 faltando).')).toBeInTheDocument();
  });

  it('restringe totais, contagem, participação, comissão e não vinculadas para comercial', async () => {
    const fetchMock = abrir({
      comercial: true,
      dados: { ...ranking, comissao_visivel: true, insights: [{ regra: 'b', texto: 'Contagem restrita' }] },
    });
    expect(await screen.findByText('1º na sua carteira')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Quantidade' })).toBeInTheDocument();
    expect(screen.getByText('Gama Seguros')).toBeInTheDocument();
    for (const texto of ['Total do período', 'Participação', 'Comissão', 'Não vinculadas', 'Contagem restrita']) {
      expect(screen.queryByText(texto)).not.toBeInTheDocument();
    }
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/nao-vinculadas'))).toBe(false);
  });
});
