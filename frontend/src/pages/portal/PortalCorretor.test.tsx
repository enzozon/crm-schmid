import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getQueryCacheSize } from '../../api/queryCache';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const CORRETOR_A = {
  id: 'u-corretor-a',
  nome: 'Corretora Horizonte Ltda',
  email: 'horizonte@exemplo.test',
  papel: 'corretor' as const,
  termo_pendente: false,
};

const CORRETOR_B = {
  id: 'u-corretor-b',
  nome: 'Corretora Pinheiros Ltda',
  email: 'pinheiros@exemplo.test',
  papel: 'corretor' as const,
  termo_pendente: false,
};

const REFERENCIAS_MOCK = {
  seguradoras: [
    {
      codigo: 'bradesco',
      nome: 'Bradesco Seguros',
      mapa: [{ referencia: '2026-10-31', fonte: 'mapa_pdf' }],
      premio: [{ competencia: '2026-10-01' }],
    },
  ],
};

const PRODUCAO_A_MOCK = {
  seguradora: 'bradesco',
  referencia: '2026-10-31',
  periodo: 'mes',
  corretor: { nome: 'Corretora Horizonte Ltda' },
  total: 120_000,
  itens_total: 42,
  pct_real_obj: 108.5,
  sparkline: [80_000, 95_000, 120_000],
  kpis: [
    { produto: 'auto', realizado: 70_000, itens: 25, pct_real_obj: 112.0, sparkline: [50, 60, 70] },
    { produto: 'residencial', realizado: 30_000, itens: 10, pct_real_obj: 98.4 },
    { produto: 'demais_re', realizado: 20_000, itens: 7, pct_real_obj: 105.0 },
  ],
};

const PRODUCAO_B_MOCK = {
  seguradora: 'bradesco',
  referencia: '2026-10-31',
  periodo: 'mes',
  corretor: { nome: 'Corretora Pinheiros Ltda' },
  total: 45_000,
  itens_total: 15,
  pct_real_obj: 92.0,
  kpis: [{ produto: 'auto', realizado: 45_000, itens: 15, pct_real_obj: 92.0 }],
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
        return jsonResponse({
          versao: '1.0-rascunho',
          texto: 'RASCUNHO — Termo de uso do Portal do Corretor Schmid.',
          aceito: termoAceito,
        });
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
    expect(screen.getByText('Versão 1.0-rascunho')).toBeInTheDocument();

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
        body: JSON.stringify({ versao: '1.0-rascunho' }),
      }),
    );
  });

  it('exibe "—" quando a API retorna segurado nulo nas parcelas e envia busca no corpo POST', async () => {
    window.history.replaceState(null, '', '/portal/parcelas');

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
        return jsonResponse({
          total: 2,
          itens: [
            {
              apolice: '1000200030',
              parcela: '01/06',
              produto: 'auto',
              premio: 1250.5,
              segurado: null,
            },
            {
              apolice: '1000200031',
              parcela: '02/06',
              produto: 'residencial',
              premio: 480.0,
              segurado: 'Maria Exemplo Fictícia',
            },
          ],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const lista = await screen.findByRole('list', { name: 'Lista de parcelas aceitas' });
    const cards = within(lista).getAllByRole('listitem');
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent('1000200030');
    expect(within(cards[0]!).getByText('—')).toBeInTheDocument();
    expect(cards[1]).toHaveTextContent('Maria Exemplo Fictícia');

    // Validação de tamanho mínimo da busca (3-60 caracteres)
    const searchInput = screen.getByLabelText('Buscar por segurado ou apólice');
    fireEvent.change(searchInput, { target: { value: 'ab' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
    expect(screen.getByText('Digite entre 3 e 60 caracteres para buscar.')).toBeInTheDocument();

    // Busca válida enviada no corpo POST, nunca na query string
    fireEvent.change(searchInput, { target: { value: 'Maria' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/portal/parcelas/consulta',
        expect.objectContaining({
          method: 'POST',
          credentials: 'include',
          body: JSON.stringify({
            seguradora: 'bradesco',
            competencia: '2026-10-01',
            pagina: 1,
            busca: 'Maria',
          }),
        }),
      );
    });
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
        return jsonResponse({ serie: [] });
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

  it('exibe comparativo com rótulo base estimada e evolução vazia com mensagem padrão', async () => {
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
        return jsonResponse({
          seguradora: 'bradesco',
          referencia: '2026-10-31',
          modo: 'proporcional',
          ano_atual: 2026,
          ano_anterior: 2025,
          valor_atual: 150_000,
          valor_base: 125_000,
          diferenca: 25_000,
          variacao_pct: 20.0,
          base_estimada: true,
          permite_ano_cheio: false,
          por_produto: [
            {
              produto: 'auto',
              valor_atual: 100_000,
              valor_base: 80_000,
              diferenca: 20_000,
              variacao_pct: 25.0,
              base_estimada: true,
            },
          ],
        });
      }
      if (url.includes('/portal/evolucao')) {
        return jsonResponse({ serie: [] });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Comparativo anual' })).toBeInTheDocument();
    expect(await screen.findByText('base estimada')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '2025 cheio' })).toBeDisabled();

    const evolucaoLinks = screen.getAllByRole('link', { name: 'Evolução' });
    fireEvent.click(evolucaoLinks[0]!);
    expect(
      await screen.findByRole('heading', { name: 'Sua produção ainda não foi carregada' }),
    ).toBeInTheDocument();
  });
});
