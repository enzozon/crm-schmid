import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FontesBradesco } from '../../api/producao';
import { App } from '../../App';

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Helena Gestora',
  email: 'helena@exemplo.test',
  papel: 'gestor' as const,
};

const ADMIN_ME = {
  id: 'u-admin',
  nome: 'Eva Administrativa',
  email: 'eva@exemplo.test',
  papel: 'administrativo' as const,
};

const COMERCIAL_ME = {
  id: 'u-com',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const MESES_LISTA: FontesBradesco['meses'] = [
  { mes: '2026-11-01', consulta: 'inteiro' },
  { mes: '2026-07-01', consulta: 'parcial' },
  { mes: '2026-03-01', consulta: 'sem_leitura' },
];

const NOVEMBRO_INTEIRO: FontesBradesco = {
  mes: '2026-11-01',
  meses: MESES_LISTA,
  consulta: {
    situacao: 'inteiro',
    lida_em: '2026-12-02T14:00:00Z',
    lida_de: '2026-11-01',
    lida_ate: '2026-11-30',
    total: '127747.05',
    soma_crua: '152262.65',
    frota: '12480.00',
    endosso: '3915.60',
    corretoras_fora: '8120.00',
    frotas_sem_item_0: 2,
  },
  mapa: {
    origem: 'bi_xlsx',
    corte: '2026-11-30',
    total: '126081.80',
  },
  premio_aceito: {
    competencia: '2026-11-01',
    total: '125013.95',
  },
  sem_diferenca_mapa: null,
  sem_diferenca_premio_aceito: null,
  corretoras: [
    {
      nome: 'Farol Verde Teste',
      fora: false,
      consulta: '9840.00',
      mapa: null,
      premio_aceito: '0.00',
      dif_mapa: null,
      dif_premio_aceito: '-9840.00',
    },
    {
      nome: 'Lua Nova Exemplo',
      fora: false,
      consulta: '15320.75',
      mapa: '12980.75',
      premio_aceito: '16450.30',
      dif_mapa: '-2340.00',
      dif_premio_aceito: '1129.55',
    },
    {
      nome: 'Pedra Azul de Mentira',
      fora: false,
      consulta: '22875.90',
      mapa: '24310.45',
      premio_aceito: '18002.00',
      dif_mapa: '1434.55',
      dif_premio_aceito: '-4873.90',
    },
    {
      nome: 'Aurora Fictícia Seguros',
      fora: false,
      consulta: '31500.00',
      mapa: '31500.00',
      premio_aceito: '33820.60',
      dif_mapa: '0.00',
      dif_premio_aceito: '2320.60',
    },
    {
      nome: 'Rio Claro Modelo',
      fora: true,
      consulta: '8120.00',
      mapa: '8420.00',
      premio_aceito: '6100.00',
      dif_mapa: null,
      dif_premio_aceito: null,
    },
  ],
};

const JULHO_PARCIAL: FontesBradesco = {
  mes: '2026-07-01',
  meses: MESES_LISTA,
  consulta: {
    situacao: 'parcial',
    lida_em: '2026-12-30T12:00:00Z',
    lida_de: '2026-07-07',
    lida_ate: '2026-07-31',
    total: '90600.40',
    soma_crua: '108000.00',
    frota: '8860.80',
    endosso: '2780.08',
    corretoras_fora: '5765.20',
    frotas_sem_item_0: 0,
  },
  mapa: {
    origem: 'mapa_pdf',
    corte: '2026-07-31',
    total: '89518.08',
  },
  premio_aceito: {
    competencia: '2026-07-01',
    total: '88759.90',
  },
  sem_diferenca_mapa: 'periodo_diferente',
  sem_diferenca_premio_aceito: 'periodo_diferente',
  corretoras: [
    {
      nome: 'Lua Nova Exemplo',
      fora: false,
      consulta: '10877.73',
      mapa: '9216.33',
      premio_aceito: '11679.71',
      dif_mapa: null,
      dif_premio_aceito: null,
    },
  ],
};

const MARCO_SEM_LEITURA: FontesBradesco = {
  mes: '2026-03-01',
  meses: MESES_LISTA,
  consulta: {
    situacao: 'sem_leitura',
    lida_em: null,
    lida_de: null,
    lida_ate: null,
    total: null,
    soma_crua: null,
    frota: null,
    endosso: null,
    corretoras_fora: null,
    frotas_sem_item_0: null,
  },
  mapa: {
    origem: 'mapa_pdf',
    corte: '2026-03-31',
    total: '110951.98',
  },
  premio_aceito: {
    competencia: '2026-03-01',
    total: '110012.28',
  },
  sem_diferenca_mapa: 'sem_consulta',
  sem_diferenca_premio_aceito: 'sem_consulta',
  corretoras: [
    {
      nome: 'Aurora Fictícia Seguros',
      fora: false,
      consulta: null,
      mapa: '27720.00',
      premio_aceito: '29762.13',
      dif_mapa: null,
      dif_premio_aceito: null,
    },
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('BradescoFontesPage (/producao/bradesco/fontes)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 30, 12) });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('mês inteiro: abre no último encerrado, mostra as três fontes, resumo de fora, aviso do Mapa e diferenças', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes');
    const chamadas: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      chamadas.push(url.pathname + url.search);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        return jsonResponse(NOVEMBRO_INTEIRO);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const fontesSection = await screen.findByRole('region', { name: 'As três fontes' });
    expect(screen.getByRole('heading', { name: 'Comparar fontes' })).toBeInTheDocument();

    // Sincroniza ?mes=AAAA-MM-01 na URL sem disparar segunda chamada
    await waitFor(() => {
      expect(window.location.search).toBe('?mes=2026-11-01');
    });
    expect(chamadas.filter((c) => c.includes('/producao/bradesco/fontes'))).toEqual([
      '/producao/bradesco/fontes',
    ]);

    // Seletor com a lista de meses da API
    const select = screen.getByLabelText('Mês') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.text)).toEqual([
      'Novembro 2026',
      'Julho 2026 (parcial)',
      'Março 2026 (sem leitura)',
    ]);
    expect(select.value).toBe('2026-11-01');

    // Três quadros lado a lado e aviso de corretoras fora no Mapa
    expect(fontesSection).toHaveTextContent(/Consulta Expressa.*127\.747,05/);
    expect(fontesSection).toHaveTextContent(/lida em 02\/12\/2026 · emissões de 01\/11 a 30\/11/);
    expect(fontesSection).toHaveTextContent(/Mapa de Produção.*126\.081,80/);
    expect(fontesSection).toHaveTextContent(/planilha do BI · corte em 30\/11\/2026/);
    expect(fontesSection).toHaveTextContent(/Inclui as corretoras fora\./);
    expect(fontesSection).toHaveTextContent(/Prêmio Aceito.*125\.013,95/);
    expect(fontesSection).toHaveTextContent(/arquivo de Prêmio Aceito de 11\/2026/);

    // Texto fixo
    expect(screen.getByText(/Prêmio Aceito não bate mês a mês/)).toBeInTheDocument();
    expect(screen.getByText(/Nada aqui muda as Metas\./)).toBeInTheDocument();

    // Quadro do que a Consulta deixou de fora
    const foraSection = screen.getByRole('region', { name: 'O que a Consulta deixou de fora' });
    expect(foraSection).toHaveTextContent(/Tudo o que a Consulta listou.*152\.262,65/);
    expect(foraSection).toHaveTextContent(/Frota.*− R\$\s12\.480,00/);
    expect(foraSection).toHaveTextContent(/Endosso.*− R\$\s3\.915,60/);
    expect(foraSection).toHaveTextContent(/Corretoras fora.*− R\$\s8\.120,00/);
    expect(foraSection).toHaveTextContent(/Valor da Consulta.*127\.747,05/);
    expect(foraSection).toHaveTextContent(
      /2 frotas vieram sem a linha de total; os itens delas foram contados um a um\./,
    );

    // A tela mantém a ordem que a API mandou
    const tabelaSection = screen.getByRole('region', { name: 'Diferença por corretora' });
    expect(within(tabelaSection).queryByText(/\bbate\b|\bnão bate\b/i)).not.toBeInTheDocument();
    expect(document.querySelector('.cf .alert-error, .cf .badge-error')).toBeNull();
    const linhas = within(tabelaSection).getAllByRole('row').slice(1);
    expect(linhas).toHaveLength(5);
    expect(linhas[0]).toHaveTextContent(/Farol Verde Teste.*não aparece.*só em uma fonte.*R\$\s0,00/);
    expect(linhas[1]).toHaveTextContent(/Lua Nova Exemplo.*− R\$\s2\.340,00/);
    expect(linhas[2]).toHaveTextContent(/Pedra Azul de Mentira.*\+ R\$\s1\.434,55/);
    expect(linhas[3]).toHaveTextContent(/Aurora Fictícia Seguros.*R\$\s0,00/);
    expect(linhas[4]).toHaveTextContent(
      /Rio Claro Modelo.*fora da conta.*8\.420,00.*fora da Consulta.*6\.100,00.*fora da Consulta/,
    );
  });

  it('parcela retirada negativa entra somando, para a conta fechar', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-11-01');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        return jsonResponse({
          ...NOVEMBRO_INTEIRO,
          consulta: {
            ...NOVEMBRO_INTEIRO.consulta,
            soma_crua: '576.00',
            frota: '300.00',
            endosso: '-50.00',
            corretoras_fora: '16.00',
            total: '310.00',
          },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const fora = await screen.findByRole('region', { name: 'O que a Consulta deixou de fora' });
    expect(fora).toHaveTextContent(/Frota.*− R\$\s300,00/);
    expect(fora).toHaveTextContent(/apólice\+ R\$\s50,00/);
    expect(fora).toHaveTextContent(/gestão− R\$\s16,00/);
    expect(fora).toHaveTextContent(/Valor da ConsultaR\$\s310,00/);
  });

  it('parcial: exibe aviso com primeiro dia lido e motivo período diferente nas diferenças', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-07-01');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        expect(url.searchParams.get('mes')).toBe('2026-07-01');
        return jsonResponse(JULHO_PARCIAL);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const tituloAviso = await screen.findByText(/Julho está incompleto na Consulta\./);
    const aviso = tituloAviso.closest('[role="status"]')!;
    expect(aviso).toHaveTextContent(/Ela começa em 07\/07/);

    const tabelaSection = screen.getByRole('region', { name: 'Diferença por corretora' });
    const linha = within(tabelaSection).getAllByRole('row')[1]!;
    expect(linha).toHaveTextContent(/Lua Nova Exemplo.*10\.877,73.*9\.216,33.*período diferente.*11\.679,71.*período diferente/);
  });

  it('sem leitura: mostra "Sem leitura", oculta quadro de fora e mantém Mapa e Prêmio Aceito', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-03-01');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        return jsonResponse(MARCO_SEM_LEITURA);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const tituloAviso = await screen.findByText(/Março não tem Consulta Expressa\./);
    expect(tituloAviso.closest('[role="status"]')).toBeInTheDocument();

    const fontesSection = screen.getByRole('region', { name: 'As três fontes' });
    expect(fontesSection).toHaveTextContent(/Consulta Expressa.*Sem leitura.*nunca foi lida/);
    expect(fontesSection).toHaveTextContent(/Mapa de Produção.*110\.951,98/);
    expect(fontesSection).toHaveTextContent(/Prêmio Aceito.*110\.012,28/);

    expect(
      screen.queryByRole('region', { name: 'O que a Consulta deixou de fora' }),
    ).not.toBeInTheDocument();

    const tabelaSection = screen.getByRole('region', { name: 'Diferença por corretora' });
    const linha = within(tabelaSection).getAllByRole('row')[1]!;
    expect(linha).toHaveTextContent(/Aurora Fictícia Seguros.*sem leitura.*27\.720,00.*sem Consulta.*29\.762,13.*sem Consulta/);
  });

  it('sem leitura com o fim do mês ainda na janela: não diz que o mês se perdeu', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-07-01');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      return jsonResponse({ ...MARCO_SEM_LEITURA, mes: '2026-07-01' });
    });
    render(<App />);
    expect(await screen.findByText(/Julho ainda não tem Consulta Expressa\./)).toBeInTheDocument();
  });

  it('sem Mapa: mostra "Sem arquivo" no quadro e nas diferenças do Mapa', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-11-01');
    const semMapa: FontesBradesco = {
      ...NOVEMBRO_INTEIRO,
      mapa: { origem: null, corte: null, total: null },
      sem_diferenca_mapa: 'sem_fonte',
      corretoras: [
        {
          nome: 'Aurora Fictícia Seguros',
          fora: false,
          consulta: '31500.00',
          mapa: null,
          premio_aceito: '33820.60',
          dif_mapa: null,
          dif_premio_aceito: '2320.60',
        },
      ],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) return jsonResponse(semMapa);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const fontesSection = await screen.findByRole('region', { name: 'As três fontes' });
    expect(fontesSection).toHaveTextContent(/Mapa de Produção.*Sem arquivo/);

    const tabelaSection = screen.getByRole('region', { name: 'Diferença por corretora' });
    const linha = within(tabelaSection).getAllByRole('row')[1]!;
    expect(linha).toHaveTextContent(/Aurora Fictícia Seguros.*31\.500,00.*sem arquivo.*sem arquivo.*33\.820,60.*\+ R\$\s2\.320,60/);
  });

  it('sem Prêmio Aceito: mostra "Sem arquivo" no quadro e nas diferenças de Prêmio Aceito', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-11-01');
    const semPremio: FontesBradesco = {
      ...NOVEMBRO_INTEIRO,
      premio_aceito: { competencia: null, total: null },
      sem_diferenca_premio_aceito: 'sem_fonte',
      corretoras: [
        {
          nome: 'Aurora Fictícia Seguros',
          fora: false,
          consulta: '31500.00',
          mapa: '31500.00',
          premio_aceito: null,
          dif_mapa: '0.00',
          dif_premio_aceito: null,
        },
      ],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) return jsonResponse(semPremio);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const fontesSection = await screen.findByRole('region', { name: 'As três fontes' });
    expect(fontesSection).toHaveTextContent(/Prêmio Aceito.*Sem arquivo/);

    const tabelaSection = screen.getByRole('region', { name: 'Diferença por corretora' });
    const linha = within(tabelaSection).getAllByRole('row')[1]!;
    expect(linha).toHaveTextContent(/Aurora Fictícia Seguros.*31\.500,00.*31\.500,00.*R\$\s0,00.*sem arquivo.*sem arquivo/);
  });

  it.each([
    ['administrativo', ADMIN_ME],
    ['comercial', COMERCIAL_ME],
  ])('papel sem acesso (%s): cai em Acesso restrito sem chamar a API', async (_papel, me) => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes');
    const chamadas: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      chamadas.push(url.pathname);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(me);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(chamadas.some((c) => c.includes('/producao/bradesco/fontes'))).toBe(false);
    expect(screen.queryByRole('link', { name: 'Fontes' })).not.toBeInTheDocument();
  });

  it('401: encerra sessão e redireciona para /entrar', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        return jsonResponse({ detail: 'Sessão expirada' }, 401);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/entrar');
    });
  });

  it('erro com tentar de novo: exibe alerta e recarrega ao clicar em Tentar novamente', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes');
    let falhar = true;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        return falhar
          ? jsonResponse({ detail: 'Falha temporária no servidor.' }, 500)
          : jsonResponse(NOVEMBRO_INTEIRO);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Falha temporária no servidor.');
    falhar = false;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));

    expect(await screen.findByRole('region', { name: 'As três fontes' })).toHaveTextContent(
      /127\.747,05/,
    );
  });

  it('resposta atrasada: trocar de mês depressa descarta a resposta do mês anterior', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/fontes?mes=2026-11-01');

    let resolverJulho: ((res: Response) => void) | null = null;
    let resolverMarco: ((res: Response) => void) | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) return Promise.resolve(jsonResponse(GESTOR_ME));
      if (url.pathname.endsWith('/producao/bradesco/fontes')) {
        const mes = url.searchParams.get('mes');
        if (mes === '2026-07-01') {
          return new Promise<Response>((resolve) => {
            resolverJulho = resolve;
          });
        }
        if (mes === '2026-03-01') {
          return new Promise<Response>((resolve) => {
            resolverMarco = resolve;
          });
        }
        return Promise.resolve(jsonResponse(NOVEMBRO_INTEIRO));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    });

    render(<App />);

    await screen.findByRole('region', { name: 'As três fontes' });
    const select = screen.getByLabelText('Mês') as HTMLSelectElement;

    // Troca depressa para julho e em seguida para março antes de julho responder
    fireEvent.change(select, { target: { value: '2026-07-01' } });
    fireEvent.change(select, { target: { value: '2026-03-01' } });

    await waitFor(() => {
      expect(resolverJulho).not.toBeNull();
      expect(resolverMarco).not.toBeNull();
    });

    // Março responde primeiro
    resolverMarco!(jsonResponse(MARCO_SEM_LEITURA));
    expect(await screen.findByText(/Março não tem Consulta Expressa\./)).toBeInTheDocument();

    // Resposta atrasada de julho chega depois e deve ser ignorada
    resolverJulho!(jsonResponse(JULHO_PARCIAL));
    await new Promise((r) => setTimeout(r, 20));

    expect(screen.getByText(/Março não tem Consulta Expressa\./)).toBeInTheDocument();
    expect(screen.queryByText(/Julho está incompleto na Consulta\./)).not.toBeInTheDocument();
  });
});
