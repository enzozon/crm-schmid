import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const FILA_MOCK = {
  abas: {
    match_nome: 2,
    sem_cnpj: 1,
  },
  itens: [
    {
      id: 101,
      tipo: 'match_nome',
      corretor_id: null,
      corretor_nome: null,
      resumo: 'seguradora: mapfre; nome: ALPHA CORR SEG',
      candidato: {
        corretor_id: '11111111-1111-4111-8111-111111111111',
        nome: 'ALPHA CORRETORA DE SEGUROS LTDA',
        score: 96.4,
      },
      pre_aprovado: true,
    },
    {
      id: 102,
      tipo: 'sem_cnpj',
      corretor_id: null,
      corretor_nome: null,
      resumo: 'linha 45; nome: CORRETORA SEM DOC',
      candidato: null,
      pre_aprovado: false,
    },
  ],
  total: 3,
};

describe('BaseCorretoresRevisaoPage (/base-corretores/revisao)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra botões de decisão, filtros por tipo, aprovar pré-aprovados e desfazer apenas para gestor', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.includes('/base-corretores/revisao/101/decisao') && method === 'POST') {
        return jsonResponse({ id: 101, decisao: 'aprovar' });
      }
      if (url.includes('/base-corretores/revisao/101/desfazer') && method === 'POST') {
        return jsonResponse({ detail: 'decisao_final' }, 409);
      }
      if (
        url.includes('/base-corretores/revisao/pre-aprovados/aprovar') &&
        method === 'POST'
      ) {
        return jsonResponse({ aplicados: 1, erros: [] });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Fila de revisão' }),
    ).toBeInTheDocument();

    // Filtros por tipo (aguarda carregamento da fila)
    expect(await screen.findByRole('button', { name: /Todos\s*3/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Match por nome\s*2/i })).toBeInTheDocument();
    const semCnpjFiltro = screen.getByRole('button', { name: /Sem CNPJ\s*1/i });
    expect(semCnpjFiltro).toBeInTheDocument();

    // Item 101 com candidato, score e botões de decisão
    const row101 = screen.getByText('#101').closest('tr')!;
    expect(
      within(row101).getByText('ALPHA CORRETORA DE SEGUROS LTDA'),
    ).toBeInTheDocument();
    expect(within(row101).getByText('96%')).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Aprovar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Trocar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Nova' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Ignorar' })).toBeInTheDocument();

    // Aprovar item 101 -> exibe Desfazer
    fireEvent.click(within(row101).getByRole('button', { name: 'Aprovar' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/101/decisao',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ acao: 'aprovar' }),
        }),
      );
    });

    const desfazerBtn = await within(row101).findByRole('button', { name: 'Desfazer' });
    fireEvent.click(desfazerBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Esta decisão é final e não pode ser desfeita.',
    );

    // Botão de lote "Aprovar todos os pré-aprovados"
    const batchBtn = screen.getByRole('button', { name: /Aprovar todos os pré-aprovados/i });
    fireEvent.click(batchBtn);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/pre-aprovados/aprovar',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    expect(
      await screen.findByText(/1 item pré-aprovado confirmado/i),
    ).toBeInTheDocument();

    // Filtrar por aba Sem CNPJ
    fireEvent.click(semCnpjFiltro);
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\/revisao\?.*tipo=sem_cnpj/),
        expect.anything(),
      );
    });
  });

  it('exibe modo somente leitura sem botões de decisão para usuário comercial', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-com',
          nome: 'Carlos Comercial',
          email: 'carlos@exemplo.test',
          papel: 'comercial',
        });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText(/Modo somente leitura — apenas gestores podem decidir/i),
    ).toBeInTheDocument();
    expect(await screen.findByText('#101')).toBeInTheDocument();

    expect(
      screen.queryByRole('button', { name: /Aprovar todos os pré-aprovados/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprovar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Trocar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Nova' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ignorar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
  });

  it('exibe modo somente leitura sem botões quando API responde 403 para administrativo', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-adm',
          nome: 'Beatriz Admin',
          email: 'bia@exemplo.test',
          papel: 'administrativo',
        });
      }
      if (url.includes('/base-corretores/revisao')) {
        return new Response(null, { status: 403 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText(/Modo somente leitura — apenas gestores podem decidir/i),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', { name: 'Visualização restrita à gestão' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprovar' })).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Aprovar todos os pré-aprovados/i }),
    ).not.toBeInTheDocument();
  });
});
