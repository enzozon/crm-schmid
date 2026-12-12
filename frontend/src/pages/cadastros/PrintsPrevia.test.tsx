import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PrintsPrevia } from './PrintsPrevia';

// Só dados fictícios: os "PNG" são bytes quaisquer.
const EXECUCAO = 'eeeeeeee-0000-4000-8000-000000000001';

afterEach(() => {
  vi.restoreAllMocks();
});

function preparar(falha?: number) {
  const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const n = Number(String(url).split('/').pop());
    if (n === falha) return new Response('{"detail":"Print indisponível"}', { status: 404 });
    return new Response(new Blob([`png-${n}`], { type: 'image/png' }), { status: 200 });
  });
  let contador = 0;
  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:print-${++contador}`);
  const revogar = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  return { fetchSpy, revogar };
}

describe('PrintsPrevia', () => {
  it('carrega cada print com a sessão e abre o grande num modal que o Esc fecha', async () => {
    const { fetchSpy, revogar } = preparar();
    const { unmount } = render(<PrintsPrevia execucaoId={EXECUCAO} prints={['documento', 'final']} />);

    expect(await screen.findByRole('img', { name: 'Etapa 1' })).toBeInTheDocument();
    expect(await screen.findByRole('img', { name: 'Etapa 2' })).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining(`/robos/execucoes/${EXECUCAO}/prints/2`),
      expect.objectContaining({ credentials: 'include' }),
    );

    fireEvent.click(screen.getByRole('button', { name: /Etapa 2 · Tela final/ }));
    const dialogo = await screen.findByRole('dialog', { name: /Etapa 2 · Tela final/ });
    expect(within(dialogo).getByRole('img', { name: 'Etapa 2' })).toBeInTheDocument();

    fireEvent(dialogo, new Event('cancel')); // o que o navegador dispara no Esc
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    unmount();
    expect(revogar).toHaveBeenCalledTimes(2);
  });

  it('avisa quando um print não está disponível', async () => {
    preparar(1);
    render(<PrintsPrevia execucaoId={EXECUCAO} prints={['documento', 'final']} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Etapa 1 · Documento: print indisponível');
    expect(await screen.findByRole('img', { name: 'Etapa 2' })).toBeInTheDocument();
  });

  it('não cria blob URL para print que chega depois de desmontar', async () => {
    let liberar: (r: Response) => void = () => {};
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      () => new Promise<Response>((resolve) => (liberar = resolve)),
    );
    const criar = vi.spyOn(URL, 'createObjectURL');
    const { unmount } = render(<PrintsPrevia execucaoId={EXECUCAO} prints={['final']} />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(1));
    unmount();
    liberar(new Response(new Blob(['png-1'], { type: 'image/png' }), { status: 200 }));
    await new Promise((r) => setTimeout(r, 0));
    expect(criar).not.toHaveBeenCalled();
  });
});
