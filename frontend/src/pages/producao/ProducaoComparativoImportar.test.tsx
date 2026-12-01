import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import {
  ADMIN_ME,
  COMERCIAL_ME,
  COMPARATIVO_FIXTURE,
  GESTOR_ME,
  HISTORICO_FIXTURE,
  PREVIA_DIVERGENTE_FIXTURE,
  REFERENCIAS_ATIVAS,
} from '../../test/fixtures/producaoFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Comparativo, Importar e Histórico (permissões e fluxos)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('Comparativo exibe modo proporcional/ano cheio, base estimada (*), base indisponível (—) e trata 409', async () => {
    window.history.replaceState(null, '', '/producao/comparativo');
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) return jsonResponse(COMPARATIVO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Comparativo 2025 × 2026' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('*')).toBeInTheDocument();
    expect(screen.getByText('Base indisponível')).toBeInTheDocument();

    // Troca para ano cheio
    fireEvent.click(screen.getByRole('button', { name: '2025 ano cheio' }));
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('modo=ano_cheio'))).toBe(true);
    });
    unmount();

    // 409 base ausente -> estado vazio
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) {
        return jsonResponse({ detail: 'Base do ano anterior ausente' }, 409);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByRole(
        'heading',
        { name: 'Falta a base do ano anterior' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    // Comercial não vê botão Importar
    expect(screen.queryByRole('link', { name: /Importar/i })).not.toBeInTheDocument();
  });

  it('comercial recebe acesso restrito em /producao/importar e /producao/historico sem chamar API de importações', async () => {
    window.history.replaceState(null, '', '/producao/importar');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/importacoes'),
      ),
    ).toBe(false);
    unmount();

    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/historico');
    const fetchSpy2 = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      fetchSpy2.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/importacoes'),
      ),
    ).toBe(false);
  });

  it('administrativo faz upload com referência opcional, vincula ocorrência, exige motivo ao forçar, trata 409 e consulta histórico', async () => {
    window.history.replaceState(null, '', '/producao/importar');
    let confirmCalls = 0;
    let lastConfirmBody: string | null = null;
    let uploadedReferencia: FormDataEntryValue | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.includes('/corretores') && method === 'GET') {
        return jsonResponse({
          itens: [
            {
              id: 'corr-alpha',
              tipo: 'pj',
              nome: 'Alpha Corretora Fictícia Ltda',
              documento: '11.***.***/0001-**',
              susep: '20260001',
              etapa: 'ativo',
              responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
              atualizado_em: '2026-11-25T10:00:00Z',
            },
          ],
          total: 1,
          por_etapa: { ativo: 1 },
        });
      }
      if (url.endsWith('/producao/importacoes') && method === 'POST') {
        if (init?.body instanceof FormData) {
          uploadedReferencia = init.body.get('referencia');
        }
        return jsonResponse(PREVIA_DIVERGENTE_FIXTURE, 201);
      }
      if (url.includes('/producao/importacoes/imp-prev-1/confirmar') && method === 'POST') {
        confirmCalls += 1;
        lastConfirmBody = typeof init?.body === 'string' ? init.body : null;
        if (confirmCalls === 1) {
          return jsonResponse({ detail: 'Snapshot ativo alterado' }, 409);
        }
        return jsonResponse(HISTORICO_FIXTURE.itens[0], 200);
      }
      if (url.includes('/producao/importacoes') && method === 'GET') {
        return jsonResponse(HISTORICO_FIXTURE);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Importar arquivos de produção' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();

    const refUploadInput = screen.getByLabelText(/Referência opcional/i);
    fireEvent.change(refUploadInput, { target: { value: '2026-11-25' } });

    const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]');
    expect(fileInput).not.toBeNull();

    const fakePdf = new File(['%PDF-1.4 ficticio'], 'Mapa_Producao_Ficticio.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(fileInput!, { target: { files: [fakePdf] } });

    // Prévia aparece com total diverge e aviso de substituição; upload enviou referência opcional
    expect(await screen.findByText(/total diverge ✗/i)).toBeInTheDocument();
    expect(uploadedReferencia).toBe('2026-11-25');
    expect(screen.getByText(/substituirá o snapshot ativo/i)).toBeInTheDocument();

    // Botão Confirmar bloqueado até preencher motivo (>= 10 chars)
    const confirmarBtn = screen.getByRole('button', { name: 'Confirmar e publicar' });
    expect(confirmarBtn).toBeDisabled();

    // Vincula ocorrência pendente
    const selectVinculo = screen.getByLabelText(/Vincular Delta Corretora Fictícia/i);
    fireEvent.change(selectVinculo, { target: { value: 'corr-alpha' } });

    // Preenche motivo de forçar
    const motivoInput = screen.getByLabelText(/Motivo para forçar publicação/i);
    fireEvent.change(motivoInput, {
      target: { value: 'Divergência conferida com relatório oficial' },
    });
    expect(confirmarBtn).not.toBeDisabled();

    // 1ª tentativa retorna 409 -> mensagem obrigatória da spec
    fireEvent.click(confirmarBtn);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A produção mudou desde a prévia; gere a prévia de novo.',
    );

    // 2ª tentativa publica com sucesso e envia vínculo + substitui_esperado + motivo
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar e publicar' }));
    expect(await screen.findByText('Publicado')).toBeInTheDocument();
    expect(lastConfirmBody).toContain('imp-ativo-antigo');
    expect(lastConfirmBody).toContain('corr-alpha');

    // Navega para Histórico
    fireEvent.click(screen.getByRole('link', { name: 'Ver histórico' }));
    expect(
      await screen.findByRole('heading', { name: 'Histórico de importações' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Mapa_2026_11_25.pdf')).toBeInTheDocument();
    expect(screen.getByText('Diferença de centavos validada com a assessoria')).toBeInTheDocument();
  });
});
