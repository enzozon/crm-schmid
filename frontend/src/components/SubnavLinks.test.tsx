import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Link, RouterProvider } from '../router';
import { SubnavLinks } from './SubnavLinks';

describe('SubnavLinks', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('rola a aba ativa para dentro da área visível e sinaliza bordas com mais itens', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    const { container } = render(
      <RouterProvider>
        <SubnavLinks ariaLabel="Navegação teste">
          <Link to="/cadastros" className="producao-subnav-link">
            Acompanhamento
          </Link>
          <Link to="/cadastros/configuracao" className="producao-subnav-link" aria-current="page">
            Configuração
          </Link>
        </SubnavLinks>
      </RouterProvider>,
    );

    const ativo = screen.getByRole('link', { name: 'Configuração' });
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'nearest', inline: 'nearest' });
    expect(ativo).toHaveAttribute('aria-current', 'page');

    const nav = screen.getByRole('navigation', { name: 'Navegação teste' });
    Object.defineProperty(nav, 'scrollWidth', { configurable: true, value: 600 });
    Object.defineProperty(nav, 'clientWidth', { configurable: true, value: 320 });
    Object.defineProperty(nav, 'scrollLeft', { configurable: true, value: 40 });

    fireEvent.scroll(nav);

    const wrapper = container.querySelector('.producao-subnav-scroll');
    await waitFor(() => {
      expect(wrapper).toHaveAttribute('data-scroll-esq', 'true');
      expect(wrapper).toHaveAttribute('data-scroll-dir', 'true');
    });
  });
});
