import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

// Só dados fictícios.
function itemFicticio(n: number) {
  return {
    id: `aaaaaaaa-0000-4000-8000-00000000000${n}`,
    corretor_id: `bbbbbbbb-0000-4000-8000-00000000000${n}`,
    corretor_nome: `Corretora Fictícia ${n}`,
    etapa: 'ativo',
    motivo: 'Receita: BAIXADA',
    seguradoras: [],
    data_pedido: '2026-12-20',
    status: 'pendente',
    criado_por_nome: 'Gestora Fictícia',
    decidido_por_nome: null,
    decidido_em: null,
    motivo_decisao: null,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function abrirHome(papel: string, respostaInativacoes: () => Response | Promise<Response>) {
  window.history.replaceState(null, '', '/');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel });
    }
    if (url.endsWith('/health')) {
      return json({ status: 'ok' });
    }
    if (url.endsWith('/base-corretores/inativacoes?status=pendente')) {
      return respostaInativacoes();
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return spy;
}

describe('HomePage (/) — aviso de inativações', () => {
  afterEach(() => vi.restoreAllMocks());

  it('mostra aviso no plural com link Conferir para gestor com pendências', async () => {
    abrirHome('gestor', () => json([itemFicticio(1), itemFicticio(2), itemFicticio(3)]));

    expect(
      await screen.findByText('3 corretoras com situação irregular na Receita para conferir'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Conferir' })).toHaveAttribute(
      'href',
      '/base-corretores/inativacoes',
    );
  });

  it('usa singular quando há 1 corretora pendente', async () => {
    abrirHome('gestor', () => json([itemFicticio(1)]));

    expect(
      await screen.findByText('1 corretora com situação irregular na Receita para conferir'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Conferir' })).toHaveAttribute(
      'href',
      '/base-corretores/inativacoes',
    );
  });

  it('não mostra aviso quando há 0 pendentes', async () => {
    const spy = abrirHome('gestor', () => json([]));

    expect(await screen.findByText('API: ok')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        spy.mock.calls.some(([u]) => String(u).endsWith('/base-corretores/inativacoes?status=pendente')),
      ).toBe(true),
    );
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Conferir' })).not.toBeInTheDocument();
  });

  it('não mostra aviso nem atrapalha a tela quando a API falha', async () => {
    const spy = abrirHome('gestor', () => json({ detail: 'erro' }, 500));

    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    expect(await screen.findByText('API: ok')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        spy.mock.calls.some(([u]) => String(u).endsWith('/base-corretores/inativacoes?status=pendente')),
      ).toBe(true),
    );
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('outro papel não consulta inativações nem vê o aviso', async () => {
    const spy = abrirHome('comercial', () => json([itemFicticio(1)]));

    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    expect(await screen.findByText('API: ok')).toBeInTheDocument();
    expect(
      spy.mock.calls.some(([u]) => String(u).includes('/base-corretores/inativacoes')),
    ).toBe(false);
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
  });
});

describe('HomePage (/) — lembrete da Justos', () => {
  afterEach(() => vi.restoreAllMocks());

  function abrir(resposta: () => Response) {
    window.history.replaceState(null, '', '/');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel: 'comercial' });
      }
      if (url.endsWith('/health')) return json({ status: 'ok' });
      if (url.endsWith('/justos/renda/lembrete')) return resposta();
      return new Response(null, { status: 404 });
    });
    render(<App />);
  }

  it('avisa com link para a Justos quando há pendência', async () => {
    abrir(() => json({ pendentes: 1 }));
    expect(await screen.findByText(/ainda não foi publicada nas Metas/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Abrir a Justos' })).toHaveAttribute('href', '/producao/justos');
  });

  it.each([
    ['nada pendente', () => json({ pendentes: 0 })],
    ['erro na consulta', () => json({ detail: 'erro' }, 500)],
    ['sem acesso às Metas', () => json({ detail: 'erro' }, 403)],
  ])('não avisa nem quebra a tela: %s', async (_caso, resposta) => {
    const respondida = vi.fn(resposta);
    abrir(respondida);
    expect(await screen.findByText('API: ok')).toBeInTheDocument();
    await waitFor(() => expect(respondida).toHaveBeenCalled());
    await act(() => new Promise((r) => setTimeout(r)));
    expect(screen.queryByText(/ainda não foi publicada nas Metas/)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
