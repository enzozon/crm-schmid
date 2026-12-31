import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../../auth/AuthContext';
import { RouterProvider } from '../../router';
import { ProducaoSubnav } from './ProducaoSubnav';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderSubnav(papel: 'gestor' | 'administrativo' | 'comercial' | 'corretor', path = '/producao/bradesco/fontes') {
  window.history.replaceState(null, '', path);
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) {
      return jsonResponse({
        id: 'u-1',
        nome: 'Pessoa Teste',
        email: 'pessoa@exemplo.test',
        papel,
      });
    }
    return new Response(null, { status: 404 });
  });

  return render(
    <RouterProvider>
      <AuthProvider>
        <ProducaoSubnav />
      </AuthProvider>
    </RouterProvider>,
  );
}

describe('ProducaoSubnav (aba Fontes)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra a aba Fontes ativa para gestor na rota /producao/bradesco/fontes', async () => {
    renderSubnav('gestor');
    const link = await screen.findByRole('link', { name: 'Fontes' });
    expect(link).toHaveAttribute('href', '/producao/bradesco/fontes');
    expect(link).toHaveAttribute('aria-current', 'page');
  });

  it.each(['administrativo', 'comercial', 'corretor'] as const)(
    'oculta a aba Fontes para %s',
    async (papel) => {
      renderSubnav(papel, '/producao/bradesco');
      await screen.findByRole('link', { name: 'Visão geral' });
      expect(screen.queryByRole('link', { name: 'Fontes' })).not.toBeInTheDocument();
    },
  );

  it('mostra o retorno da Ezze na rota /producao/ezze', async () => {
    renderSubnav('gestor', '/producao/ezze');
    const nav = await screen.findByRole('navigation', { name: 'Navegação da Ezze' });
    expect(nav).toHaveTextContent('Trocar seguradora');
  });
});
