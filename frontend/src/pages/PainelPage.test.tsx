import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Ana Gestora',
  email: 'ana@exemplo.test',
  papel: 'gestor' as const,
};

const COMERCIAL_ME = {
  id: 'u-com',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const RESUMO_30 = {
  acessos: 128,
  usuarios_ativos: 9,
  convites_pendentes: 2,
  convites_criados: 4,
  eventos_seguranca: 3,
};

const RESUMO_7 = {
  acessos: 31,
  usuarios_ativos: 9,
  convites_pendentes: 2,
  convites_criados: 1,
  eventos_seguranca: 0,
};

const ACESSOS_DIA = [
  { dia: '2026-12-01', acessos: 12 },
  { dia: '2026-12-02', acessos: 19 },
  { dia: '2026-12-03', acessos: 15 },
];

const ULTIMO_ACESSO = [
  {
    usuario_id: 'u-gestor',
    email: 'ana@exemplo.test',
    nome: 'Ana Gestora',
    papel: 'gestor',
    ultimo_acesso_em: '2026-12-03T13:10:00Z',
  },
  {
    usuario_id: 'u-pendente',
    email: 'diego@exemplo.test',
    nome: 'Diego Pendente',
    papel: 'comercial',
    ultimo_acesso_em: null,
  },
];

describe('PainelPage (/painel)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renderiza cards, gráfico, último acesso e troca o período entre 30 e 7 dias', async () => {
    window.history.replaceState(null, '', '/painel');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/painel/resumo?dias=30')) {
        return jsonResponse(RESUMO_30);
      }
      if (url.endsWith('/painel/resumo?dias=7')) {
        return jsonResponse(RESUMO_7);
      }
      if (url.includes('/painel/acessos-por-dia')) {
        return jsonResponse(ACESSOS_DIA);
      }
      if (url.endsWith('/painel/ultimo-acesso')) {
        return jsonResponse(ULTIMO_ACESSO);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Painel' })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe('Painel · CRM Schmid'));

    // Menu visível para gestor
    expect(screen.getByRole('link', { name: 'Painel' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Auditoria' })).toBeInTheDocument();

    // 5 cards renderizados com valores de 30 dias
    const kpis = await screen.findByRole('region', { name: 'Indicadores do painel' });
    expect(within(kpis).getByText('128')).toBeInTheDocument();
    expect(within(kpis).getByText('9')).toBeInTheDocument();
    expect(within(kpis).getByText('2')).toBeInTheDocument();
    expect(within(kpis).getByText('4')).toBeInTheDocument();
    expect(within(kpis).getByText('3')).toBeInTheDocument();

    // Gráfico renderizado
    expect(
      screen.getByRole('img', { name: 'Gráfico de acessos por dia nos últimos 30 dias' }),
    ).toBeInTheDocument();

    // Tabela de último acesso
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText('ana@exemplo.test')).toBeInTheDocument();
    expect(within(tabela).getByText('diego@exemplo.test')).toBeInTheDocument();
    expect(within(tabela).getByText('Nunca acessou')).toBeInTheDocument();

    // Troca o filtro para 7 dias
    const btn7 = screen.getByRole('button', { name: '7 dias' });
    fireEvent.click(btn7);
    expect(btn7).toHaveAttribute('aria-pressed', 'true');

    expect(await within(kpis).findByText('31')).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/painel/resumo?dias=7',
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/painel/acessos-por-dia?dias=7',
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    );
  });

  it('mostra cards zerados e gráfico vazio sem erro quando não há eventos', async () => {
    window.history.replaceState(null, '', '/painel');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.includes('/painel/resumo')) {
        return jsonResponse({
          acessos: 0,
          usuarios_ativos: 0,
          convites_pendentes: 0,
          convites_criados: 0,
          eventos_seguranca: 0,
        });
      }
      if (url.includes('/painel/acessos-por-dia')) {
        return jsonResponse([]);
      }
      if (url.endsWith('/painel/ultimo-acesso')) {
        return jsonResponse([]);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('Sem acessos no período')).toBeInTheDocument();
    expect(await screen.findByText('Nenhum usuário encontrado.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('exibe mensagem sem acesso quando a API responde 403', async () => {
    window.history.replaceState(null, '', '/painel');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      return jsonResponse({ detail: 'Sem permissão' }, 403);
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.getByText(/não tem permissão para acessar o painel/i)).toBeInTheDocument();
  });

  it('oculta itens Painel e Auditoria do menu e bloqueia rota para comercial', async () => {
    window.history.replaceState(null, '', '/painel');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      return new Response(null, { status: 403 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Painel' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Auditoria' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Usuários' })).not.toBeInTheDocument();
  });

  it('exibe estado de erro com botão Tentar novamente quando a API falha', async () => {
    window.history.replaceState(null, '', '/painel');
    let falhar = true;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (falhar) {
        return jsonResponse({ detail: 'Erro interno' }, 500);
      }
      if (url.includes('/painel/resumo')) {
        return jsonResponse(RESUMO_30);
      }
      if (url.includes('/painel/acessos-por-dia')) {
        return jsonResponse(ACESSOS_DIA);
      }
      if (url.endsWith('/painel/ultimo-acesso')) {
        return jsonResponse(ULTIMO_ACESSO);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Não foi possível carregar os indicadores do painel.',
      );
    });

    falhar = false;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));

    expect(await screen.findByText('128')).toBeInTheDocument();
  });
});
