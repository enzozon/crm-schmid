import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';

describe('App', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('exibe carregamento e depois "API: ok" quando /api/health responde ok', async () => {
    let resolveFetch!: (value: Response) => void;
    const fetchPromise = new Promise<Response>((resolve) => {
      resolveFetch = resolve;
    });

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockReturnValue(fetchPromise);

    render(<App />);

    expect(screen.getByRole('heading', { name: 'CRM Schmid' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Carregando...');

    resolveFetch(
      new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    expect(await screen.findByText('API: ok')).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith('/api/health');
  });

  it('exibe "API indisponível" quando a requisição falha', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Falha de rede'));

    render(<App />);

    expect(await screen.findByText('API indisponível')).toBeInTheDocument();
  });

  it('exibe "API indisponível" quando /api/health retorna erro HTTP', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(null, { status: 503 }),
    );

    render(<App />);

    expect(await screen.findByText('API indisponível')).toBeInTheDocument();
  });
});
