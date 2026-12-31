import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../api/schema';
import { App } from '../../App';

type Producao = components['schemas']['ProducaoEzze'];
type Mes = components['schemas']['MesEzze'];
type Numero = components['schemas']['NumeroEzze'];

const num = (apolices: number, endossos: number, valor_total_centavos: number, liquido_centavos: number): Numero => ({
  apolices,
  endossos,
  valor_total_centavos,
  liquido_centavos,
});

const linha = (atual: Numero, fechado: Numero | null = null, ajuste: Numero | null = null) => ({
  atual,
  fechado,
  ajuste,
});

const corretora = (id: string, nome: string, atual: Numero, fechado: Numero | null = null, ajuste: Numero | null = null) => ({
  corretor_id: id,
  nome,
  ...linha(atual, fechado, ajuste),
});

const NOVEMBRO_FECHADO: Mes = {
  mes: '2026-11-01',
  aberto: false,
  dados_em: '2026-12-05T12:30:00Z',
  fechado_em: '2026-12-05T12:30:00Z',
  fechado_depois_do_prazo: false,
  atual: num(11, 13, 1181180, 1100000),
  fechado: num(10, 12, 1073800, 1000000),
  ajuste: num(1, 1, 107380, 100000),
  corretoras: [
    // API manda em ordem alfabética; a tela deve ordenar por maior líquido.
    corretora('alfa', 'Alfa Fictícia', num(4, 5, 429520, 400000), num(4, 4, 429520, 400000), num(0, 1, 0, 0)),
    corretora('beta', 'Beta Fictícia', num(7, 8, 751660, 700000), num(6, 8, 644280, 600000), num(1, 0, 107380, 100000)),
  ],
  sem_corretora: [],
  lider_a_conferir: null,
  transporte: null,
  a_parte: null,
  boleto_a_conferir: null,
  endossos_divergentes: 0,
  apolices_a_conferir: 0,
  apolices_fora_da_lista: 0,
  apolices_fora: 0,
  canceladas_cotador: 0,
  situacao_cotador_a_conferir: 0,
};

const DEZEMBRO_ABERTO: Mes = {
  mes: '2026-12-01',
  aberto: true,
  dados_em: '2026-12-28T15:30:00Z',
  fechado_em: null,
  fechado_depois_do_prazo: false,
  atual: num(16, 20, 2147600, 2000000),
  fechado: null,
  ajuste: null,
  corretoras: [
    // Ordem alfabética proposital (Alfa < Beta) com Beta maior que Alfa no líquido.
    corretora('alfa', 'Alfa Fictícia', num(5, 6, 536900, 500000)),
    corretora('beta', 'Beta Fictícia', num(8, 10, 1073800, 1000000)),
  ],
  sem_corretora: [
    {
      codigo: null,
      codigo_pf: true,
      fonte: 'portal',
      ...linha(num(1, 1, 214760, 200000)),
    },
    {
      codigo: 'COT-8891',
      codigo_pf: false,
      fonte: 'cotador',
      ...linha(num(1, 1, 0, 150000)),
    },
  ],
  lider_a_conferir: linha(num(1, 2, 161070, 150000)),
  transporte: linha(num(2, 2, 350000, 0)),
  a_parte: linha(num(1, 1, 120000, 0)),
  boleto_a_conferir: linha(num(1, 1, 450000, 419070)),
  endossos_divergentes: 2,
  apolices_a_conferir: 1,
  apolices_fora_da_lista: 0,
  apolices_fora: 3,
  canceladas_cotador: 0,
  situacao_cotador_a_conferir: 1,
};

const DADOS: Producao = {
  ano: 2026,
  dados_em: '2026-12-28T15:30:00Z',
  ultima_coleta: { coletada_em: '2026-12-28T15:30:00Z', situacao: 'ok', falha: null },
  cotador_em: '2026-12-27T10:00:00Z',
  meses: [NOVEMBRO_FECHADO, DEZEMBRO_ABERTO],
};

function abrir(papel: string, resposta: Producao | number | ((ano: string | null) => [unknown, number?] | Promise<[unknown, number?]>)) {
  const chamadas: string[] = [];
  const json = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });

  vi.stubGlobal(
    'fetch',
    vi.fn(async (entrada: RequestInfo | URL) => {
      const url = new URL(String(entrada));
      chamadas.push(url.pathname + url.search);
      if (url.pathname.endsWith('/auth/me')) {
        return json({ id: 'u', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
      }
      if (url.pathname.endsWith('/producao/ezze')) {
        if (typeof resposta === 'function') {
          const [corpo, status = 200] = await resposta(url.searchParams.get('ano'));
          return json(corpo, status);
        }
        return typeof resposta === 'number'
          ? json({ detail: 'Falha ao consultar a Ezze' }, resposta)
          : json(resposta);
      }
      return json({});
    }),
  );

  window.history.replaceState(null, '', '/producao/ezze');
  render(<App />);
  return chamadas;
}

const regiao = (nome: string | RegExp) => screen.findByRole('region', { name: nome });

describe('Produção Ezze', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('mostra mês aberto com líquido em destaque, total do ano, datas e aviso sem total do portal', async () => {
    const chamadas = abrir('gestor', DADOS);
    const resumo = await regiao('Resumo');
    expect(screen.getByRole('heading', { name: 'Produção · Ezze' })).toBeInTheDocument();
    expect(screen.getByText('Mês aberto')).toBeInTheDocument();
    expect(resumo).toHaveTextContent(/Líquido em dezembro de 2026/);
    expect(resumo).toHaveTextContent(/R\$\s20\.000,00/);
    expect(resumo).toHaveTextContent(/Valor no portal \(com IOF\).*R\$\s21\.476,00/);
    expect(resumo).toHaveTextContent(/Apólices.*16/);
    expect(resumo).toHaveTextContent(/Endossos.*20/);
    // Soma de novembro fechado (10.000) + dezembro aberto (20.000) = 30.000
    expect(resumo).toHaveTextContent(/Líquido acumulado de 2026.*R\$\s30\.000,00/);
    expect(screen.getByText(/Portal:/).parentElement).toHaveTextContent(/28\/12\/2026/);
    expect(screen.getByText(/Cotador:/).parentElement).toHaveTextContent(/27\/12\/2026/);
    expect(screen.getByRole('note')).toHaveTextContent(/sem total do portal para conferir/i);
    expect(chamadas.filter((c) => c.includes('/producao/ezze'))).toEqual(['/producao/ezze?ano=2026']);
  });

  it('ordena corretoras do maior líquido para o menor, permite buscar e exibe sem corretora (inclusive codigo_pf) e líder a conferir', async () => {
    abrir('gestor', DADOS);
    const ranking = await regiao('Por corretora');
    const linhas = () => within(ranking).getAllByRole('row').slice(1);
    expect(linhas()).toHaveLength(2);
    expect(linhas()[0]).toHaveTextContent(/Beta Fictícia.*R\$\s10\.000,00.*50,0%/);
    expect(linhas()[1]).toHaveTextContent(/Alfa Fictícia.*R\$\s5\.000,00.*25,0%/);

    fireEvent.change(within(ranking).getByLabelText('Buscar corretora'), { target: { value: 'alfa' } });
    expect(linhas()).toHaveLength(1);
    expect(linhas()[0]).toHaveTextContent('Alfa Fictícia');
    expect(linhas()[0]!.querySelector('.ezze-pos')).toHaveTextContent(/^2$/);

    const semCorretora = await regiao('Ainda sem corretora no CRM');
    const linhasSem = within(semCorretora).getAllByRole('row').slice(1);
    expect(linhasSem[0]).toHaveTextContent(/pessoa física/i);
    expect(linhasSem[0]).toHaveTextContent(/código oculto.*Portal do Corretor/);
    expect(linhasSem[0]).not.toHaveTextContent(/null/i);
    expect(linhasSem[1]).toHaveTextContent(/COT-8891/);
    expect(linhasSem[1]).toHaveTextContent(/Cotador Auto/);
    expect(within(semCorretora).queryByRole('link')).not.toBeInTheDocument();
    expect(semCorretora).toHaveTextContent(/Portal do Corretor, o CRM aplica o vínculo pelo código em uma nova coleta gravada/);
    expect(semCorretora).toHaveTextContent(/Cotador Auto procura uma correspondência única pelo nome/);

    const lider = await regiao('Líder a conferir');
    expect(lider).toHaveTextContent(/R\$\s1\.500,00/);
    expect(lider).toHaveTextContent(/R\$\s1\.610,70/);
  });

  it('mantém linhas distintas para pessoas físicas da mesma fonte com código oculto', async () => {
    const erroReact = vi.spyOn(console, 'error');
    try {
      const pessoa = DEZEMBRO_ABERTO.sem_corretora[0]!;
      abrir('gestor', {
        ...DADOS,
        meses: [{
          ...DEZEMBRO_ABERTO,
          sem_corretora: [
            pessoa,
            { ...pessoa, ...linha(num(1, 1, 107380, 100000)) },
          ],
        }],
      });

      const tabela = within(await regiao('Ainda sem corretora no CRM')).getByRole('table');
      const linhas = within(tabela).getAllByRole('row', { name: /pessoa física.*Portal do Corretor/i });
      expect(linhas).toHaveLength(2);
      expect(linhas[0]).toHaveTextContent(/R\$\s2\.000,00/);
      expect(linhas[1]).toHaveTextContent(/R\$\s1\.000,00/);
      expect(erroReact.mock.calls.flat().join(' ')).not.toMatch(/same key/i);
    } finally {
      erroReact.mockRestore();
    }
  });

  it('mostra grupos fora do total com a frase "não entra no total", ocultando líquido de transporte e pessoas/habitacional e avisando juros no boleto', async () => {
    abrir('gestor', DADOS);
    const fora = await regiao('Fora do total');
    expect(fora).toHaveTextContent(/não entra no total/i);

    const transporte = within(fora).getByRole('article', { name: 'Transporte' });
    expect(transporte).toHaveTextContent(/Valor no portal \(com IOF\).*R\$\s3\.500,00/);
    expect(transporte).not.toHaveTextContent(/líquido|R\$\s0,00/i);

    const aParte = within(fora).getByRole('article', { name: 'Pessoas e habitacional' });
    expect(aParte).toHaveTextContent(/Valor no portal \(com IOF\).*R\$\s1\.200,00/);
    expect(aParte).not.toHaveTextContent(/líquido|R\$\s0,00/i);

    const boleto = within(fora).getByRole('article', { name: 'Boleto a conferir' });
    expect(boleto).toHaveTextContent(/o líquido inclui juros/i);
    expect(boleto).toHaveTextContent(/R\$\s4\.190,70/);
    expect(boleto).toHaveTextContent(/R\$\s4\.500,00/);
  });

  it('mostra somente contagens que não somam maiores que zero', async () => {
    abrir('gestor', DADOS);
    const contagens = await regiao('Conferências do mês');
    expect(contagens).toHaveTextContent(/Situação a conferir\s*1/);
    expect(contagens).toHaveTextContent(/Fora por decisão\s*3/);
    expect(contagens).toHaveTextContent(/Endossos divergentes\s*2/);
    expect(contagens).toHaveTextContent(/Apólices a conferir\s*1/);
    expect(within(contagens).queryByText('Canceladas')).not.toBeInTheDocument();
    expect(within(contagens).queryByText('Fora da lista')).not.toBeInTheDocument();
  });

  it('mês fechado mantém número fechado, mostra ajuste separado e marca fechado depois do prazo', async () => {
    abrir('gestor', {
      ...DADOS,
      meses: [
        { ...NOVEMBRO_FECHADO, fechado_depois_do_prazo: true },
        DEZEMBRO_ABERTO,
      ],
    });
    fireEvent.click(await screen.findByRole('button', { name: /novembro de 2026/i }));
    const resumo = await regiao('Resumo');
    expect(resumo).toHaveTextContent(/Fechado depois do prazo, em 05\/12\/2026/);
    expect(resumo).toHaveTextContent(/Líquido em novembro de 2026R\$\s10\.000,00/);
    expect(resumo).toHaveTextContent(/Ajuste pós-fechamento:.*\+R\$\s1\.000,00/);
    expect(resumo).toHaveTextContent(/Atual:.*R\$\s11\.000,00/);

    const ranking = await regiao('Por corretora');
    const linhas = within(ranking).getAllByRole('row').slice(1);
    expect(linhas[0]).toHaveTextContent(/Beta Fictícia.*R\$\s6\.000,00.*ajuste \+R\$\s1\.000,00 · atual R\$\s7\.000,00/);
    expect(linhas[1]).toHaveTextContent(/Alfa Fictícia.*ajuste: \+1 endosso/);
    expect(linhas[1]).not.toHaveTextContent(/ajuste R\$\s0,00/);
    expect(resumo).toHaveTextContent(/Mês fechado entra com o valor do fechamento; os demais, com o valor atual/);
    expect(screen.getByRole('link', { name: /Trocar seguradora/ })).toHaveAttribute('href', '/producao');
  });

  it('preserva o líquido fechado quando a produção atual do mês é zero', async () => {
    abrir('gestor', {
      ...DADOS,
      meses: [{
        ...NOVEMBRO_FECHADO,
        atual: num(0, 0, 0, 0),
        ajuste: num(-10, -12, -1073800, -1000000),
      }],
    });
    const resumo = await regiao('Resumo');
    expect(resumo).toHaveTextContent(/Líquido em novembro de 2026R\$\s10\.000,00/);
    expect(resumo).toHaveTextContent(/Ajuste pós-fechamento:.*-R\$\s10\.000,00/);
    expect(resumo).toHaveTextContent(/Atual:.*R\$\s0,00/);
  });

  it('mantém o sinal do líquido negativo no mês e no acumulado', async () => {
    abrir('gestor', {
      ...DADOS,
      meses: [{ ...DEZEMBRO_ABERTO, atual: num(1, 1, -107380, -100000) }],
    });
    const resumo = await regiao('Resumo');
    expect(resumo).toHaveTextContent(/Líquido em dezembro de 2026-R\$\s1\.000,00/);
    expect(resumo).toHaveTextContent(/Líquido acumulado de 2026-R\$\s1\.000,00/);
    expect(screen.getByRole('button', { name: /dezembro de 2026: -R\$\s1\.000,00/i })).toBeInTheDocument();
  });

  it('mostra ano sem mês e ignora a resposta atrasada ao trocar de ano', async () => {
    vi.setSystemTime(new Date(2027, 0, 15, 12));
    let responderAnoAtual!: (dados: [Producao]) => void;
    const anoAtual = new Promise<[Producao]>((resolve) => { responderAnoAtual = resolve; });
    const chamadas = abrir('gestor', (ano) => ano === '2027' ? anoAtual : [{ ...DADOS, meses: [] }]);
    const seletor = await screen.findByRole('combobox', { name: 'Ano' });
    await vi.waitFor(() => expect(chamadas).toContain('/producao/ezze?ano=2027'));
    fireEvent.change(seletor, { target: { value: '2026' } });
    expect(await regiao('Nenhum mês em 2026')).toBeInTheDocument();

    await act(async () => responderAnoAtual([{ ...DADOS, ano: 2027 }]));
    expect(screen.getByRole('region', { name: 'Nenhum mês em 2026' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Resumo' })).not.toBeInTheDocument();
  });

  it('mês encerrado sem fechamento mostra "nenhuma coleta fechou este mês"', async () => {
    abrir('gestor', {
      ...DADOS,
      meses: [{ ...DEZEMBRO_ABERTO, aberto: false, fechado_em: null }],
    });
    expect(await screen.findByText(/nenhuma coleta fechou este mês/i)).toBeInTheDocument();
  });

  it('última coleta com falha mostra aviso com motivo e mantém os dados', async () => {
    abrir('gestor', {
      ...DADOS,
      ultima_coleta: { coletada_em: '2026-12-28T16:00:00Z', situacao: 'falha', falha: 'navegador_sem_login' },
    });
    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent(/navegador do robô não está logado no portal da Ezze/i);
    expect(alerta).toHaveTextContent(/dados exibidos continuam mantidos/i);
    expect(alerta).not.toHaveTextContent('navegador_sem_login');
    expect(await regiao('Por corretora')).toBeInTheDocument();
  });

  it('última coleta incompleta mostra aviso e mantém os dados', async () => {
    abrir('gestor', {
      ...DADOS,
      ultima_coleta: { coletada_em: '2026-12-28T16:30:00Z', situacao: 'incompleta', falha: null },
    });
    const alertaInc = await screen.findByRole('alert');
    expect(alertaInc).toHaveTextContent(/incompleta.*teto de consultas/i);
    expect(await regiao('Por corretora')).toBeInTheDocument();
  });

  it('gestor chega pela escolha da seguradora', async () => {
    const json = (corpo: unknown, status = 200) =>
      new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });
    vi.stubGlobal(
      'fetch',
      vi.fn(async (entrada: RequestInfo | URL) => {
        const url = new URL(String(entrada));
        if (url.pathname.endsWith('/auth/me')) {
          return json({ id: 'u', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: 'gestor' });
        }
        if (url.pathname.endsWith('/producao/ezze')) return json(DADOS);
        if (url.pathname.endsWith('/metas/configuracao')) return json({ editor: true });
        if (url.pathname.endsWith('/justos/renda/titulares')) return json([]);
        return json({});
      }),
    );
    window.history.replaceState(null, '', '/producao');
    render(<App />);
    fireEvent.click(await screen.findByRole('link', { name: /Abrir Ezze/i }));
    expect(await screen.findByRole('heading', { name: 'Produção · Ezze' })).toBeInTheDocument();
  });

  it('vazio sem coleta mostra "Nenhuma coleta ainda"', async () => {
    abrir('gestor', { ano: 2026, dados_em: null, ultima_coleta: null, cotador_em: null, meses: [] });
    expect(await screen.findByRole('region', { name: 'Nenhuma coleta ainda' })).toBeInTheDocument();
  });

  it('mostra o motivo da falha quando ainda não há nenhum dado disponível', async () => {
    abrir('gestor', {
      ano: 2026,
      dados_em: null,
      ultima_coleta: { coletada_em: '2026-12-28T16:00:00Z', situacao: 'falha', falha: 'erro_portal' },
      cotador_em: null,
      meses: [],
    });
    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent(/o portal respondeu com erro/i);
    expect(alerta).not.toHaveTextContent(/dados exibidos continuam mantidos/i);
    expect(await regiao('Nenhum dado disponível')).toBeInTheDocument();
  });

  it('erro na leitura permite tentar novamente e carrega os dados', async () => {
    let tentativa = 0;
    abrir('gestor', () => {
      tentativa += 1;
      return tentativa === 1 ? [{ detail: 'Erro temporário na Ezze' }, 500] : [DADOS, 200];
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Erro temporário na Ezze');
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await regiao('Resumo')).toBeInTheDocument();
  });

  it.each(['administrativo', 'comercial'])('%s não acessa a tela nem chama a API', async (papel) => {
    const chamadas = abrir(papel, DADOS);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(chamadas.filter((c) => c.includes('/producao/ezze'))).toEqual([]);
  });

  it('corretor redireciona para /portal sem chamar a API', async () => {
    const chamadas = abrir('corretor', DADOS);
    await vi.waitFor(() => expect(window.location.pathname).toBe('/portal'));
    expect(chamadas.filter((c) => c.includes('/producao/ezze'))).toEqual([]);
  });
});
