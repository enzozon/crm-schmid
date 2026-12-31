import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  PortalComparativo,
  PortalEvolucao,
  PortalParcelasResponse,
  PortalProducao,
  PortalReferencias,
  PortalTermo,
} from '../../api/portal';
import { getQueryCacheSize } from '../../api/queryCache';
import type { UsuarioSessao } from '../../api/types';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

const CORRETOR_A: UsuarioSessao = {
  id: 'u-corretor-a',
  nome: 'Corretora Horizonte Ltda',
  email: 'horizonte@exemplo.test',
  papel: 'corretor',
  termo_pendente: false,
  mfa_ativo: false,
  mfa_pendente: false,
  mfa_dispensado: false,
};

const CORRETOR_B: UsuarioSessao = {
  id: 'u-corretor-b',
  nome: 'Corretora Pinheiros Ltda',
  email: 'pinheiros@exemplo.test',
  papel: 'corretor',
  termo_pendente: false,
  mfa_ativo: false,
  mfa_pendente: false,
  mfa_dispensado: false,
};

const REFERENCIAS_MOCK: PortalReferencias = {
  seguradoras: [
    {
      codigo: 'bradesco',
      mapa: [{ referencia: '2026-10-31' }],
      premio: [{ competencia: '2026-10-01' }],
    },
  ],
};

const PRODUCAO_A_MOCK: PortalProducao = {
  seguradora: 'bradesco',
  referencia: '2026-10-31',
  periodo: 'mes',
  corretor: { nome: 'Corretora Horizonte Ltda' },
  kpis: [
    {
      produto: 'auto',
      realizado: '70000.00',
      objetivo: '62500.00',
      pct_real_obj: '112.00',
      itens: 25,
    },
    {
      produto: 'residencial',
      realizado: '30000.00',
      objetivo: '30500.00',
      pct_real_obj: '98.40',
      itens: 10,
    },
    {
      produto: 'demais_re',
      realizado: '20000.00',
      objetivo: '19000.00',
      pct_real_obj: '105.00',
      itens: 7,
    },
    {
      produto: 'total',
      realizado: '120000.00',
      objetivo: '112000.00',
      pct_real_obj: '108.50',
      itens: 42,
    },
  ],
};

const PRODUCAO_B_MOCK: PortalProducao = {
  seguradora: 'bradesco',
  referencia: '2026-10-31',
  periodo: 'mes',
  corretor: { nome: 'Corretora Pinheiros Ltda' },
  kpis: [
    {
      produto: 'auto',
      realizado: '45000.00',
      objetivo: '48900.00',
      pct_real_obj: '92.00',
      itens: 15,
    },
    {
      produto: 'total',
      realizado: '45000.00',
      objetivo: '48900.00',
      pct_real_obj: '92.00',
      itens: 15,
    },
  ],
};

describe('Portal do corretor (/portal/*)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('redireciona usuário com papel corretor de qualquer rota interna para /portal', async () => {
    window.history.replaceState(null, '', '/usuarios');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(CORRETOR_A);
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.includes('/portal/producao')) {
        return jsonResponse(PRODUCAO_A_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Minha produção' })).toBeInTheDocument();
    await waitFor(() => {
      expect(window.location.pathname).toBe('/portal');
    });
    expect(screen.queryByRole('heading', { name: 'Usuários' })).not.toBeInTheDocument();
  });

  it('bloqueia acesso no 403 termo_pendente, exibe termo rolável e libera portal após aceite', async () => {
    window.history.replaceState(null, '', '/portal');
    let termoAceito = false;

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({ ...CORRETOR_A, termo_pendente: false });
      }
      if (url.endsWith('/portal/referencias')) {
        if (!termoAceito) {
          return jsonResponse({ detail: 'termo_pendente' }, 403);
        }
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.endsWith('/portal/termo') && method === 'GET') {
        const termo: PortalTermo = {
          versao: '2026-12-01-rascunho',
          texto: 'RASCUNHO — Termo de uso do Portal do Corretor Schmid.',
          aceito: termoAceito,
        };
        return jsonResponse(termo);
      }
      if (url.endsWith('/portal/termo/aceite') && method === 'POST') {
        termoAceito = true;
        return new Response(null, { status: 204 });
      }
      if (url.includes('/portal/producao')) {
        return jsonResponse(PRODUCAO_A_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Termo de uso do portal' })).toBeInTheDocument();
    expect(
      await screen.findByRole('region', { name: 'Texto do termo de uso' }),
    ).toHaveTextContent('RASCUNHO — Termo de uso do Portal do Corretor Schmid.');
    expect(screen.getByText('Versão 2026-12-01-rascunho')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Li e aceito' }));

    expect(await screen.findByRole('heading', { name: 'Minha produção' })).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/portal/termo/aceite',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-Requested-With': 'crm',
          'Content-Type': 'application/json',
        }),
        body: JSON.stringify({ versao: '2026-12-01-rascunho' }),
      }),
    );
  });

  it('exibe "—" quando segurado é nulo, formata premio decimal em string, envia CSRF no POST e trata 429', async () => {
    window.history.replaceState(null, '', '/portal/parcelas');
    let retornar429 = false;

    const parcelasMock: PortalParcelasResponse = {
      total: 2,
      pagina: 1,
      por_pagina: 50,
      itens: [
        {
          apolice: '1000200030',
          parcela: '01/06',
          produto: 'auto',
          premio: '1250.50',
          segurado: null,
        },
        {
          apolice: '1000200031',
          parcela: '02/06',
          produto: 're_sem_classificacao',
          premio: '480.00',
          segurado: 'Maria Exemplo Fictícia',
        },
      ],
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(CORRETOR_A);
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.endsWith('/portal/parcelas/consulta') && method === 'POST') {
        if (retornar429) {
          return jsonResponse(
            { detail: 'Muitas consultas; tente mais tarde' },
            429,
            { 'Retry-After': '60' },
          );
        }
        return jsonResponse(parcelasMock);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const lista = await screen.findByRole('list', { name: 'Lista de parcelas aceitas' });
    const cards = within(lista).getAllByRole('listitem');
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent('1000200030');
    expect(cards[0]).toHaveTextContent(/R\$\s*1\.250,50/);
    expect(within(cards[0]!).getByText('—')).toBeInTheDocument();
    expect(cards[1]).toHaveTextContent('Maria Exemplo Fictícia');
    expect(cards[1]).toHaveTextContent('RE sem classificação');

    // Validação de tamanho mínimo da busca (3-60 caracteres)
    const searchInput = screen.getByLabelText('Buscar por segurado ou apólice');
    fireEvent.change(searchInput, { target: { value: 'ab' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Digite entre 3 e 60 caracteres para buscar.');

    // Busca válida enviada no corpo POST com CSRF, nunca na query string
    fireEvent.change(searchInput, { target: { value: 'Maria' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/portal/parcelas/consulta',
        expect.objectContaining({
          method: 'POST',
          credentials: 'include',
          headers: expect.objectContaining({
            'X-Requested-With': 'crm',
            'Content-Type': 'application/json',
          }),
          body: JSON.stringify({
            seguradora: 'bradesco',
            competencia: '2026-10-01',
            pagina: 1,
            busca: 'Maria',
          }),
        }),
      );
    });

    // 429 com Retry-After exibe mensagem clara com tempo de espera
    retornar429 = true;
    fireEvent.change(searchInput, { target: { value: '100020' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
    expect(
      await screen.findByText('Limite de consultas atingido. Aguarde 1 minuto e tente novamente.'),
    ).toBeInTheDocument();
  });

  it('limpa o cache em memória no logout e não reaproveita dados ao trocar de conta', async () => {
    window.history.replaceState(null, '', '/portal');
    let contaAtual: 'a' | 'b' | null = 'a';

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        if (contaAtual === 'a') return jsonResponse(CORRETOR_A);
        if (contaAtual === 'b') return jsonResponse(CORRETOR_B);
        return new Response(null, { status: 401 });
      }
      if (url.endsWith('/auth/logout') && method === 'POST') {
        contaAtual = null;
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/auth/login') && method === 'POST') {
        return jsonResponse({ etapa: 'verificar', expira_em: new Date(Date.now() + 600_000).toISOString() }, 202);
      }
      if (url.endsWith('/auth/2fa/verificar')) {
        contaAtual = 'b';
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.includes('/portal/producao')) {
        return jsonResponse(contaAtual === 'b' ? PRODUCAO_B_MOCK : PRODUCAO_A_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('Corretora Horizonte Ltda')).toBeInTheDocument();
    expect(await screen.findByText(/R\$\s*120\.000/)).toBeInTheDocument();
    expect(getQueryCacheSize()).toBeGreaterThan(0);

    // Logout limpa cache em memória e volta para /entrar
    fireEvent.click(screen.getByRole('button', { name: 'Sair' }));
    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument();
    expect(getQueryCacheSize()).toBe(0);

    // Novo login como corretor B busca dados novos e não mostra nada de A
    fireEvent.change(screen.getByLabelText('E-mail'), {
      target: { value: 'pinheiros@exemplo.test' },
    });
    fireEvent.change(screen.getByLabelText('Senha'), {
      target: { value: 'senha-segura-corretor-b' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }));
    fireEvent.change(await screen.findByLabelText('Código do autenticador'), { target: { value: '012345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }));


    expect(await screen.findByText('Corretora Pinheiros Ltda')).toBeInTheDocument();
    expect((await screen.findAllByText(/R\$\s*45\.000/)).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText(/R\$\s*120\.000/)).not.toBeInTheDocument();

    const producaoCalls = fetchSpy.mock.calls.filter(([input]) =>
      String(input).includes('/portal/producao'),
    );
    expect(producaoCalls.length).toBeGreaterThanOrEqual(2);
  });

  it('limpa cache ao receber 401 durante consulta do portal', async () => {
    window.history.replaceState(null, '', '/portal');
    let expirar = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(CORRETOR_A);
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.includes('/portal/producao')) {
        return jsonResponse(PRODUCAO_A_MOCK);
      }
      if (url.includes('/portal/evolucao')) {
        if (expirar) {
          return new Response(null, { status: 401 });
        }
        const vazio: PortalEvolucao = { serie: [] };
        return jsonResponse(vazio);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText(/R\$\s*120\.000/)).toBeInTheDocument();
    expect(getQueryCacheSize()).toBeGreaterThan(0);

    expirar = true;
    const evolucaoLinks = screen.getAllByRole('link', { name: 'Evolução' });
    fireEvent.click(evolucaoLinks[0]!);

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument();
    expect(getQueryCacheSize()).toBe(0);
  });

  it('exibe comparativo com rotulo_base, base indisponível no ano cheio e soma evolução decimal corretamente', async () => {
    window.history.replaceState(null, '', '/portal/comparativo');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(CORRETOR_A);
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse(REFERENCIAS_MOCK);
      }
      if (url.includes('/portal/comparativo')) {
        if (url.includes('modo=ano_cheio')) {
          const semBase: PortalComparativo = {
            seguradora: 'bradesco',
            referencia: '2026-10-31',
            modo: 'ano_cheio',
            produto: 'total',
            ano_atual: 2026,
            ano_anterior: 2025,
            valor_atual: 150_000,
            valor_base: null,
            variacao_pct: null,
            base_estimada: false,
            rotulo_base: null,
          };
          return jsonResponse(semBase);
        }
        const comp: PortalComparativo = {
          seguradora: 'bradesco',
          referencia: '2026-10-31',
          modo: 'proporcional',
          produto: 'total',
          ano_atual: 2026,
          ano_anterior: 2025,
          valor_atual: 150_000,
          valor_base: 125_000,
          variacao_pct: 20.0,
          base_estimada: true,
          rotulo_base: 'base estimada',
        };
        return jsonResponse(comp);
      }
      if (url.includes('/portal/evolucao')) {
        const evo: PortalEvolucao = {
          serie: [
            { competencia: '2026-09-01', auto: '10000.50', re: '5000.50' },
          ],
        };
        return jsonResponse(evo);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Comparativo anual' })).toBeInTheDocument();
    expect(await screen.findByText('base estimada')).toBeInTheDocument();
    expect(screen.getByText(/Diferença: \+R\$\s*25 mil/)).toBeInTheDocument();

    // Modo ano cheio sem base de 31/12 mantém valor atual e avisa que base está indisponível
    fireEvent.click(screen.getByRole('button', { name: '2025 cheio' }));
    expect(await screen.findByText('Base do ano anterior indisponível')).toBeInTheDocument();
    expect(screen.getByText(/R\$\s*150\.000/)).toBeInTheDocument();

    // Evolução soma corretamente strings Decimal (10000.50 + 5000.50 = 15001 -> R$ 15 mil)
    const evolucaoLinks = screen.getAllByRole('link', { name: 'Evolução' });
    fireEvent.click(evolucaoLinks[0]!);
    expect(await screen.findByText('set/26')).toBeInTheDocument();
    const linha = screen.getByRole('row', { name: /set\/26/ });
    const celulas = within(linha).getAllByRole('cell').map((c) => c.textContent?.replace(/\s/g, ' '));
    expect(celulas).toEqual(['R$ 10.001', 'R$ 5.001', 'R$ 15.001']);

    // Com filtro de produto não há divisão: a linha mostra só mês e Total
    fireEvent.click(screen.getByRole('button', { name: 'Auto' }));
    await waitFor(() => expect(screen.queryByRole('columnheader', { name: 'RE' })).toBeNull());
    const semDivisao = await screen.findByRole('row', { name: /set\/26/ });
    expect(within(semDivisao).getAllByRole('cell')).toHaveLength(1);
  });
});
