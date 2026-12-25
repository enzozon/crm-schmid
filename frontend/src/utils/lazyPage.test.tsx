import { Suspense } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CHUNK_RELOAD_KEY,
  ChunkErrorBoundary,
  aoFalharPedaco,
  lazyPage,
  semRecarga,
  tentarRecarregarAposDeploy,
} from './lazyPage';

describe('lazyPage e recuperação de chunk após deploy', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('recarrega uma vez quando um chunk falha ao carregar e evita laço na segunda falha', async () => {
    const recarregar = vi.fn();
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});

    const PaginaQuebrada = lazyPage(
      () => Promise.reject(new TypeError('Failed to fetch dynamically imported module')),
      { recarregar },
    );

    const { unmount } = render(
      <ChunkErrorBoundary>
        <Suspense fallback={<p>Carregando…</p>}>
          <PaginaQuebrada />
        </Suspense>
      </ChunkErrorBoundary>,
    );

    await waitFor(() => expect(recarregar).toHaveBeenCalledTimes(1));
    expect(window.sessionStorage.getItem(CHUNK_RELOAD_KEY)).not.toBeNull();
    unmount();

    // Segunda tentativa imediata (pós-reload) não pode entrar em laço: mostra erro amigável
    const PaginaAindaQuebrada = lazyPage(
      () => Promise.reject(new TypeError('Failed to fetch dynamically imported module')),
      { recarregar },
    );

    render(
      <ChunkErrorBoundary onReload={recarregar}>
        <Suspense fallback={<p>Carregando…</p>}>
          <PaginaAindaQuebrada />
        </Suspense>
      </ChunkErrorBoundary>,
    );

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível carregar esta página/i,
    );
    expect(recarregar).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Recarregar página' }));
    expect(recarregar).toHaveBeenCalledTimes(2);
    consoleError.mockRestore();
  });

  it('permite recarregar novamente após o intervalo de proteção contra laço', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-21T12:00:00Z'));
    const recarregar = vi.fn();

    expect(tentarRecarregarAposDeploy(recarregar)).toBe(true);
    expect(tentarRecarregarAposDeploy(recarregar)).toBe(false);
    expect(recarregar).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(20_000);
    expect(tentarRecarregarAposDeploy(recarregar)).toBe(true);
    expect(recarregar).toHaveBeenCalledTimes(2);
  });

  it('não recarrega pela falha de um pedaço com reserva, mas recarrega pelas outras', async () => {
    vi.useFakeTimers();
    const recarregar = vi.fn();
    // Como o Vite: avisa a janela primeiro e só depois rejeita o import, com o mesmo erro.
    const importar = async () => {
      const erro = new TypeError('Failed to fetch dynamically imported module');
      const evento = Object.assign(new Event('vite:preloadError', { cancelable: true }), {
        payload: erro,
      });
      aoFalharPedaco(evento, recarregar);
      throw erro;
    };

    await expect(semRecarga(importar())).rejects.toThrow('Failed to fetch');
    await vi.advanceTimersByTimeAsync(100);
    expect(recarregar).not.toHaveBeenCalled();
    expect(window.sessionStorage.getItem(CHUNK_RELOAD_KEY)).toBeNull();

    await expect(importar()).rejects.toThrow('Failed to fetch');
    await vi.advanceTimersByTimeAsync(100);
    expect(recarregar).toHaveBeenCalledTimes(1);
  });
});
