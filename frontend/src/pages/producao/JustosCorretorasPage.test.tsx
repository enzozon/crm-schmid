import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { CotacoesJustos, RankingJustos } from '../../api/justos';
import { JustosNaoVinculadas } from '../../components/producao/justos/JustosRanking';
import { competenciasJustos } from '../../components/producao/justos/referencia';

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

const cotacao = (corretor_id: string, nome: string, cotacoes: number | null, emitidas: number | null, conversao_bp: number | null) =>
  ({ corretor_id, nome, cotacoes, emitidas, conversao_bp, lida_em: null });
const semDado = (itens: CotacoesJustos['itens'], motivo: CotacoesJustos['sem_dado'][number]['motivo'] = 'leitura_falhou') =>
  itens.map((i) => ({ ...i, motivo }));
const semLeitura = [cotacao('alfa', 'Álfa Seguros', null, 2, null), cotacao('beta', 'Beta Seguros', null, 1, null)];
/** Como a rota responde hoje: nenhuma cotação gravada. */
const cotacoesVazias: CotacoesJustos = {
  competencia: '2026-02-01', completo: false, leitura_incompleta: null, producao_parcial: false, regra: 'regra',
  itens: semLeitura, cotam_e_nao_vendem: [], sem_cotacao: [], sem_dado: semDado(semLeitura),
  sem_ligacao: null, tem_sem_ligacao: null, sem_cadastro: null, pessoas_fisicas: null,
};
const delta = cotacao('delta', 'Delta Seguros', 64, 0, 0);
const gama = cotacao('gama', 'Gama Seguros', 0, 0, null);
const cotacoesLidas: CotacoesJustos = {
  ...cotacoesVazias, completo: true, sem_dado: [], tem_sem_ligacao: false, sem_ligacao: 0, sem_cadastro: 0,
  itens: [cotacao('alfa', 'Álfa Seguros', 16, 2, 1250), cotacao('beta', 'Beta Seguros', 10, 1, 1000), delta, gama],
  cotam_e_nao_vendem: [delta], sem_cotacao: [gama],
};

function abrir({ comercial = false, dados = ranking, cotacoes = cotacoesVazias, competencia = '2026-02-01' }: {
  comercial?: boolean;
  dados?: RankingJustos | ((competencia: string) => RankingJustos);
  cotacoes?: CotacoesJustos | null;
  competencia?: string;
} = {}) {
  const doMes = (mes: string) => typeof dados === 'function' ? dados(mes) : dados;
  const fetchMock = vi.fn(async (entrada: RequestInfo | URL) => {
    const url = new URL(String(entrada), window.location.origin);
    const json = (body: unknown) => new Response(JSON.stringify(body), {
      headers: { 'Content-Type': 'application/json' },
    });
    if (url.pathname.endsWith('/auth/me')) {
      return json({ id: 'teste', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: comercial ? 'comercial' : 'gestor' });
    }
    if (url.pathname.endsWith('/justos/corretoras/nao-vinculadas')) {
      return json({ ...doMes(url.searchParams.get('competencia')!), itens: [{ documento: null, premio_centavos: 25000, quantidade: 3 }] });
    }
    if (url.pathname.endsWith('/justos/corretoras')) return json(doMes(url.searchParams.get('competencia')!));
    if (url.pathname.endsWith('/justos/cotacoes')) return cotacoes ? json(cotacoes) : new Response('{}', { status: 500 });
    return json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  window.history.replaceState(null, '', `/producao/justos/corretoras?competencia=${competencia}&periodo=mes`);
  render(<App />);
  return fetchMock;
}

async function abrirDetalhe() {
  fireEvent.click(await screen.findByRole('button', { name: /Mais números do ranking/ }));
  return screen.getByRole('table', { name: 'Detalhe do ranking da Justos' });
}
const botao = (nome: string) => screen.findByRole('button', { name: new RegExp(`${nome}$`) });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('ranking de corretoras Justos', () => {
  it('mostra a ordem, os valores e a participação da API e preserva a posição na busca', async () => {
    abrir();
    const tabela = await abrirDetalhe();
    const linhas = within(tabela).getAllByRole('row');
    expect(linhas[1]).toHaveTextContent(/1º.*Álfa Seguros.*200,00.*33,3%.*Cresceu.*15,0%/);
    expect(linhas[2]).toHaveTextContent(/2º.*Beta Seguros/);
    expect(within(linhas[2]!).queryByText(/0,0%/)).not.toBeInTheDocument();
    expect(screen.getByText('pessoa física')).toBeInTheDocument();
    expect(screen.getByText(/maior alta/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alfa' } });
    expect(within(tabela).getAllByRole('row')).toHaveLength(2);
    expect(within(tabela).getByRole('link', { name: 'Álfa Seguros' })).toHaveAttribute(
      'href', '/producao/justos/corretoras/alfa?competencia=2026-02-01&periodo=mes',
    );
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'fantasia inexistente' } });
    expect(screen.getAllByText('Nenhuma corretora encontrada').length).toBeGreaterThan(0);
  });

  it('dá título ao insight, mantém a frase e mostra nome comprido inteiro', async () => {
    const nome = 'Corretora de Seguros e Planejamento Patrimonial Fictícia do Vale Ltda';
    abrir({ dados: { ...ranking, itens: [{ ...ranking.itens[0]!, nome }] } });
    await abrirDetalhe();
    expect(screen.getAllByRole('link', { name: nome })).toHaveLength(2);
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
    const tabela = await abrirDetalhe();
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
    await abrirDetalhe();
    expect(await screen.findByText('Sem corretora')).toBeInTheDocument();
    expect(screen.getAllByText('Nenhuma corretora no ranking')).toHaveLength(1);
  });

  it('não mostra prêmio zero inventado no mês sem detalhe', async () => {
    abrir({ dados: { ...comApolices, competencias_sem_detalhe: ['2026-02-01'] } });
    const linha = within(await abrirDetalhe()).getByText('Álfa Seguros').closest('tr');
    expect(linha).not.toHaveTextContent('200,00');
    expect(linha).toHaveTextContent('210,00');
  });

  it.each([['sem os valores na resposta', false, ranking], ['para o comercial', true, comApolices]])(
    'não mostra as colunas de cancelamento %s', async (_, comercial, dados) => {
      abrir({ comercial, dados });
      await abrirDetalhe();
      for (const texto of ['Emitida', 'Cancelada', 'Líquida', '% cancelado', 'Sem corretora', 'Cancelamento acima da média']) {
        expect(screen.queryByText(texto)).not.toBeInTheDocument();
      }
    },
  );

  it('avisa sobre a competência faltante no ano e omite situação e insights', async () => {
    const fetchMock = abrir({ dados: { ...ranking, competencias_sem_detalhe: ['2026-01-01'] } });
    fireEvent.change(await screen.findByRole('combobox', { name: 'Período' }), { target: { value: 'ano' } });
    expect(await screen.findByText('ano incompleto: faltam jan/2026')).toBeInTheDocument();
    await abrirDetalhe();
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
    fireEvent.click(await botao('Sem produção'));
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
    await abrirDetalhe();
    expect(screen.getByText('1º na sua carteira')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Quantidade' })).toBeInTheDocument();
    fireEvent.click(await botao('Sem produção'));
    expect(screen.getByText('Gama Seguros')).toBeInTheDocument();
    for (const texto of ['Total do período', 'Participação', 'Comissão', 'Não vinculadas', 'Contagem restrita']) {
      expect(screen.queryByText(texto)).not.toBeInTheDocument();
    }
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/nao-vinculadas'))).toBe(false);
  });
});

describe('quem está vendendo mais', () => {
  const muitas: RankingJustos = {
    ...ranking,
    itens: Array.from({ length: 14 }, (_, i) => ({
      posicao: i + 1, corretor_id: `c${i + 1}`, nome: `Fictícia ${i + 1}`,
      premio_centavos: i === 13 ? 0 : (20 - i) * 100000, quantidade: i === 13 ? 0 : 2,
    })),
  };

  it('destaca as três primeiras, lista as demais e abre todas sem mudar a posição na busca', async () => {
    abrir({ dados: muitas });
    const podio = await screen.findByRole('list', { name: 'As três que mais vendem' });
    expect(within(podio).getAllByRole('listitem').map((li) => li.querySelector('h3')!.textContent))
      .toEqual(['1º Fictícia 1', '2º Fictícia 2', '3º Fictícia 3']);
    const tabela = screen.getByRole('table', { name: 'Ranking de corretoras da Justos' });
    expect(within(tabela).getAllByRole('row')).toHaveLength(8);
    expect(within(tabela).getAllByRole('row')[1]).toHaveTextContent(/4º.*Fictícia 4.*17\.000/);
    // quem não vendeu no mês fica fora do ranking
    fireEvent.click(screen.getByRole('button', { name: 'Ver todas as 13 corretoras' }));
    expect(within(tabela).getAllByRole('row')).toHaveLength(11);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ficticia 12' } });
    expect(within(screen.getByRole('table', { name: 'Ranking de corretoras da Justos' })).getAllByRole('row')[1])
      .toHaveTextContent(/12º.*Fictícia 12/);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ficticia 2' } });
    expect(screen.getByText('2º')).toBeInTheDocument();
  });

  it('mostra cotações e conversão sobre o total de cotações, com a fórmula', async () => {
    abrir({ cotacoes: cotacoesLidas });
    const podio = await screen.findByRole('list', { name: 'As três que mais vendem' });
    expect(await within(podio).findByText('12,5%')).toBeInTheDocument();
    expect(within(podio).getByText('16')).toBeInTheDocument();
    expect(screen.getByText(/sobre o total de cotações/)).toHaveTextContent(/apólices emitidas no mês ÷ total de cotações do mês/);
    expect(screen.queryByText(/incompletos/)).not.toBeInTheDocument();
  });

  it('no mês corrente diz que a conversão sai quando o mês fecha, nunca 0%', async () => {
    const mes = competenciasJustos()[0]!;
    const itens = [cotacao('alfa', 'Álfa Seguros', 16, 2, null), cotacao('beta', 'Beta Seguros', null, 1, null)];
    abrir({
      competencia: mes,
      dados: (m) => m === mes ? { ...ranking, inicio: mes, fim: mes, fechado: false } : ranking,
      cotacoes: { ...cotacoesVazias, competencia: mes, producao_parcial: true, itens, sem_dado: semDado(itens) },
    });
    const podio = await screen.findByRole('list', { name: 'As três que mais vendem' });
    expect(await within(podio).findByText('16')).toBeInTheDocument();
    expect(podio).not.toHaveTextContent('%');
    expect(within(podio).getAllByText('mês aberto')).toHaveLength(2);
    const aviso = screen.getByText(/A conversão sai quando o mês fecha/);
    expect(aviso).toHaveTextContent('1 corretora sem leitura');
  });

  it.each([
    ['sem_dado', {}, /2 corretoras sem leitura/],
    ['produção parcial', { sem_dado: [], producao_parcial: true }, /apólices ainda podem crescer/],
    ['cadastro sem ligação', { sem_dado: [], tem_sem_ligacao: true }, /sem CNPJ ligado/],
    ['fora da base', { sem_dado: [], sem_cadastro: 3 }, /3 cadastros da Justos fora da nossa base/],
    ['sem explicação', { sem_dado: [] }, /alguma leitura falhou/],
    ['só sem cadastro na Justos', { sem_dado: semDado(semLeitura, 'sem_cadastro_na_justos') }, /alguma leitura falhou/],
  ])('avisa dados incompletos: %s', async (_, parte, texto) => {
    abrir({ cotacoes: { ...cotacoesVazias, ...parte } });
    expect(await screen.findByText(/dados incompletos/)).toHaveTextContent(texto);
    expect(screen.queryByText(/null|undefined|NaN/)).not.toBeInTheDocument();
  });

  it('continua útil quando só a rota de cotações falha', async () => {
    abrir({ cotacoes: null });
    expect(await screen.findByText('Não foi possível carregar as cotações.')).toBeInTheDocument();
    const podio = screen.getByRole('list', { name: 'As três que mais vendem' });
    expect(within(podio).getAllByText('sem dado')).toHaveLength(4);
    expect(await botao('Caíram')).toHaveTextContent('0');
    expect(await botao('Sem cotação')).toHaveTextContent('sem dado');
  });
});

describe('para quem ligar', () => {
  const comQuedas: RankingJustos = {
    ...ranking,
    itens: [
      { posicao: 1, corretor_id: 'alfa', nome: 'Álfa Seguros', premio_centavos: 20000000, anterior_premio_centavos: 21000000, quantidade: 2, situacao: 'caiu', variacao_bp: -480 },
      { posicao: 2, corretor_id: 'beta', nome: 'Beta Seguros', premio_centavos: 5000000, anterior_premio_centavos: 10000000, quantidade: 1, situacao: 'caiu', variacao_bp: -5000 },
      { posicao: 3, corretor_id: 'gama', nome: 'Gama Seguros', premio_centavos: 0, anterior_premio_centavos: 890000, quantidade: 0, situacao: 'parou', variacao_bp: -10000 },
    ],
  };
  const nomes = () => within(screen.getByRole('region', { name: 'Para quem ligar' })).queryAllByRole('listitem')
    .map((li) => li.textContent!.replace(/\u00a0/g, ' '));

  it('cada botão abre a sua lista com o motivo; a maior queda vem primeiro', async () => {
    abrir({ dados: comQuedas, cotacoes: cotacoesLidas });
    expect(await botao('Caíram')).toHaveTextContent('2');
    expect(nomes()).toEqual([
      'Beta SegurosEmitiu R$ 50.000 em fev/2026, 50% menos que em jan/2026.',
      'Álfa SegurosEmitiu R$ 200.000 em fev/2026, 4,8% menos que em jan/2026.',
    ]);
    fireEvent.click(await botao('Pararam'));
    expect(nomes()).toEqual(['Gama SegurosEmitiu R$ 8.900 em jan/2026 e nada em fev/2026.']);
    fireEvent.click(await botao('Cotam e não vendem'));
    expect(nomes()).toEqual(['Delta Seguros64 cotações em fev/2026 e nenhuma apólice.']);
    fireEvent.click(await botao('Sem cotação'));
    expect(nomes()).toEqual(['Gama SegurosNenhuma cotação em fev/2026.']);
    fireEvent.click(await botao('Sem produção'));
    expect(nomes()).toEqual(['Gama SegurosNenhuma apólice desde jan/2026.']);
    const titulos = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
    expect(titulos.indexOf('Quem está vendendo mais')).toBeLessThan(titulos.indexOf('Para quem ligar'));
  });

  it('com o mês aberto, compara e lista pelo último mês fechado', async () => {
    const fetchMock = abrir({
      competencia: '2026-03-01',
      dados: (m) => m === '2026-02-01' ? comQuedas
        : { ...ranking, inicio: m, fim: m, fechado: false, itens: ranking.itens.map((i) => ({ ...i, situacao: null, variacao_bp: null })) },
    });
    await screen.findByText(/50% menos que em jan\/2026/);
    const pedidos = fetchMock.mock.calls.map(([url]) => String(url));
    expect(pedidos.some((u) => u.includes('/justos/cotacoes?competencia=2026-02-01'))).toBe(true);
  });

  it('lista vazia por falta de leitura não parece ninguém para ligar', async () => {
    abrir();
    for (const nome of ['Cotam e não vendem', 'Sem cotação']) {
      fireEvent.click(await botao(nome));
      expect(await botao(nome)).toHaveTextContent('sem dado');
      expect(screen.getByText(/não quer dizer que não haja ninguém para ligar/)).toBeInTheDocument();
    }
  });

  it('sem o mês de base não afirma que ninguém caiu', async () => {
    abrir({ dados: { ...ranking, itens: [{ ...ranking.itens[0]!, situacao: 'indisponivel', variacao_bp: null }], sem_producao_meses_faltantes: ['2026-01-01'] } });
    expect(await botao('Caíram')).toHaveTextContent('sem dado');
    expect(screen.getByText(/Falta o detalhe de jan\/2026/)).toBeInTheDocument();
  });
});
