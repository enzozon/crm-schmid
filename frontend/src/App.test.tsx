import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

describe('App — sessão e navegação', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('redireciona rota interna sem sessão para /entrar', async () => {
    window.history.replaceState(null, '', '/usuarios');

    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(null, { status: 401 }));

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/entrar');
    await waitFor(() => expect(document.title).toBe('Entrar · CRM Schmid'));
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/auth/me',
      expect.objectContaining({
        method: 'GET',
        credentials: 'include',
      }),
    );
  });

  it('renderiza início autenticado, consulta /health e permite sair pelo menu do usuário', async () => {
    window.history.replaceState(null, '', '/');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.endsWith('/health')) {
        return jsonResponse({ status: 'ok' });
      }
      if (url.endsWith('/auth/logout')) {
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Olá, Ana Gestora' })).toBeInTheDocument();
    expect(await screen.findByText('Não consegui ler a produção do mês. Recarregue a página.')).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/health',
        expect.objectContaining({ method: 'GET', credentials: 'include' }),
      );
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(document.title).toBe('Início · CRM Schmid');
    expect(screen.getByRole('link', { name: 'Pular para o conteúdo principal' })).toHaveAttribute(
      'href',
      '#conteudo-principal',
    );

    fireEvent.click(screen.getByRole('button', { name: /Ana Gestora/i }));
    const sairBtn = screen.getByRole('button', { name: 'Sair' });
    fireEvent.click(sairBtn);

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/entrar');

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/auth/logout',
        expect.objectContaining({
          method: 'POST',
          credentials: 'include',
          headers: expect.objectContaining({
            'X-Requested-With': 'crm',
          }),
        }),
      );
    });
  });
});
