import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import {
  ADMIN_ME,
  COMERCIAL_ME,
  GESTOR_ME,
  HISTORICO_FIXTURE,
  NAO_VINCULADOS_FIXTURE,
  RAMOS_INTERNOS_FIXTURE,
  REFERENCIAS_ATIVAS,
  VINCULOS_FIXTURE,
} from '../../test/fixtures/producaoFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const CORRETORES_RESUMO = {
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
    {
      id: 'corr-beta',
      tipo: 'pj',
      nome: 'Beta Seguros Fictícia',
      documento: '22.***.***/0001-**',
      susep: '20260002',
      etapa: 'ativo',
      responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
      atualizado_em: '2026-11-25T10:00:00Z',
    },
  ],
  total: 2,
  por_etapa: { ativo: 2 },
};

describe('Não vinculados e Ramos internos (acesso por papel, vínculos e edição de ramo)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('comercial recebe acesso restrito em /producao/nao-vinculados e /producao/ramos-internos sem chamar rotas protegidas', async () => {
    window.history.replaceState(null, '', '/producao/nao-vinculados');
    const fetchSpy1 = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Não vinculados' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Ramos internos' })).not.toBeInTheDocument();
    expect(
      fetchSpy1.mock.calls.some(([input]) => {
        const u = typeof input === 'string' ? input : input.toString();
        return u.includes('/producao/nao-vinculados') || u.includes('/producao/vinculos');
      }),
    ).toBe(false);
    unmount();

    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/ramos-internos');
    const fetchSpy2 = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      fetchSpy2.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/ramos-internos'),
      ),
    ).toBe(false);
  });

  it('administrativo recebe acesso restrito em /producao/ramos-internos e não vê o link no subnav', async () => {
    window.history.replaceState(null, '', '/producao/ramos-internos');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Não vinculados' })).toHaveAttribute(
      'href',
      '/producao/nao-vinculados',
    );
    expect(screen.queryByRole('link', { name: 'Ramos internos' })).not.toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/ramos-internos'),
      ),
    ).toBe(false);
  });

  it('administrativo lista não vinculados, vincula ocorrência com escopo explícito e reprocessa documento PA', async () => {
    window.history.replaceState(null, '', '/producao/nao-vinculados');
    let putVinculoBody: Record<string, unknown> | null = null;
    let reprocessarBody: Record<string, unknown> | null = null;
    let vinculados = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/corretores') && method === 'GET') return jsonResponse(CORRETORES_RESUMO);
      if (url.includes('/producao/importacoes') && method === 'GET') {
        return jsonResponse(HISTORICO_FIXTURE);
      }
      if (url.includes('/producao/nao-vinculados') && method === 'GET') {
        return jsonResponse(vinculados ? [NAO_VINCULADOS_FIXTURE[1]] : NAO_VINCULADOS_FIXTURE);
      }
      if (url.endsWith('/producao/vinculos') && method === 'GET') {
        return jsonResponse(VINCULOS_FIXTURE);
      }
      if (url.endsWith('/producao/vinculos') && method === 'PUT') {
        putVinculoBody =
          typeof init?.body === 'string'
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : null;
        vinculados = true;
        return jsonResponse({
          vinculo: {
            chave_origem: 'DELTA CORRETORA FICTICIA',
            corretor_id: 'corr-beta',
            corretor_nome: 'Beta Seguros Fictícia',
            criado_em: '2026-11-30T19:00:00Z',
          },
          linhas_alteradas: 4,
        });
      }
      if (url.endsWith('/producao/vinculos/reprocessar') && method === 'POST') {
        reprocessarBody =
          typeof init?.body === 'string'
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : null;
        return jsonResponse({ linhas_alteradas: 3 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Não vinculados e de-paras' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Delta Corretora Fictícia')).toBeInTheDocument();
    expect(screen.getByText('11.***.***/0001-**')).toBeInTheDocument();
    expect(screen.getByText('ALPHA CORRETORA FICTICIA LTDA')).toBeInTheDocument();

    // Marca escopo explícito de importação
    const impCheckbox = await screen.findByRole('checkbox', { name: /Mapa PDF · 25\/11\/2026/i });
    fireEvent.click(impCheckbox);

    // Seleciona corretor e vincula
    const selectCorretor = screen.getByLabelText('Corretor para Delta Corretora Fictícia');
    fireEvent.change(selectCorretor, { target: { value: 'corr-beta' } });
    fireEvent.click(screen.getByRole('button', { name: 'Vincular' }));

    expect(
      await screen.findByText(/Vínculo salvo para Delta Corretora Fictícia/i),
    ).toBeInTheDocument();
    expect(putVinculoBody).toEqual({
      chave_origem: 'DELTA CORRETORA FICTICIA',
      corretor_id: 'corr-beta',
      importacoes: ['imp-hist-1'],
      confirmar_linhas: null,
    });
    await waitFor(() => {
      expect(screen.queryByText('Delta Corretora Fictícia')).not.toBeInTheDocument();
    });

    // Reprocessa documento PA
    const docInput = await screen.findByLabelText('Reprocessar Prêmio Aceito por CPF/CNPJ');
    fireEvent.change(docInput, { target: { value: '11.222.333/0001-81' } });
    fireEvent.click(screen.getByRole('button', { name: 'Reprocessar documento' }));

    expect(
      await screen.findByText(/Reprocessamento concluído: 3 linha\(s\) de Prêmio Aceito vinculada\(s\)/i),
    ).toBeInTheDocument();
    expect(reprocessarBody).toEqual({ documento: '11222333000181' });
  });

  it('409 confirmar_transferencia abre diálogo; cancelar não reenvia; confirmar reenvia com as linhas exibidas', async () => {
    window.history.replaceState(null, '', '/producao/nao-vinculados');
    const putCalls: Array<{
      body: Record<string, unknown> | null;
      requestedWith: string | null;
    }> = [];
    let vinculados = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/corretores') && method === 'GET') return jsonResponse(CORRETORES_RESUMO);
      if (url.includes('/producao/importacoes') && method === 'GET') {
        return jsonResponse(HISTORICO_FIXTURE);
      }
      if (url.includes('/producao/nao-vinculados') && method === 'GET') {
        return jsonResponse(vinculados ? [NAO_VINCULADOS_FIXTURE[1]] : NAO_VINCULADOS_FIXTURE);
      }
      if (url.endsWith('/producao/vinculos') && method === 'GET') {
        return jsonResponse(VINCULOS_FIXTURE);
      }
      if (url.endsWith('/producao/vinculos') && method === 'PUT') {
        const body =
          typeof init?.body === 'string'
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : null;
        const headers = new Headers(init?.headers);
        putCalls.push({ body, requestedWith: headers.get('X-Requested-With') });

        if (!body?.confirmar_linhas) {
          return jsonResponse({ detail: 'confirmar_transferencia:7' }, 409);
        }

        vinculados = true;
        return jsonResponse({
          vinculo: {
            chave_origem: 'DELTA CORRETORA FICTICIA',
            corretor_id: 'corr-beta',
            corretor_nome: 'Beta Seguros Fictícia',
            criado_em: '2026-11-30T19:00:00Z',
          },
          linhas_alteradas: 7,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('Delta Corretora Fictícia')).toBeInTheDocument();

    const impCheckbox = await screen.findByRole('checkbox', { name: /Mapa PDF · 25\/11\/2026/i });
    fireEvent.click(impCheckbox);

    const selectCorretor = screen.getByLabelText('Corretor para Delta Corretora Fictícia');
    fireEvent.change(selectCorretor, { target: { value: 'corr-beta' } });
    fireEvent.click(screen.getByRole('button', { name: 'Vincular' }));

    // 409 abre o diálogo com contagem de linhas e aviso de portal/segurado
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/7 linhas vão para Beta Seguros Fictícia/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/acesso ao portal/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/nome do segurado.*termo vigente tem revisão jurídica/i)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(putCalls).toHaveLength(1);
    expect(putCalls[0]).toEqual({
      body: {
        chave_origem: 'DELTA CORRETORA FICTICIA',
        corretor_id: 'corr-beta',
        importacoes: ['imp-hist-1'],
        confirmar_linhas: null,
      },
      requestedWith: 'crm',
    });

    // Cancelar fecha o diálogo e não envia nada
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(putCalls).toHaveLength(1);

    // Tentar novamente e confirmar reenvia com as linhas exibidas (7)
    fireEvent.click(screen.getByRole('button', { name: 'Vincular' }));
    const confirmDialog = await screen.findByRole('dialog');
    fireEvent.click(within(confirmDialog).getByRole('button', { name: 'Confirmar transferência' }));

    expect(
      await screen.findByText(/Vínculo salvo para Delta Corretora Fictícia.*7 linha\(s\)/i),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(putCalls).toHaveLength(3);
    expect(putCalls[1]?.body?.confirmar_linhas).toBe(null);
    expect(putCalls[2]).toEqual({
      body: {
        chave_origem: 'DELTA CORRETORA FICTICIA',
        corretor_id: 'corr-beta',
        importacoes: ['imp-hist-1'],
        confirmar_linhas: 7,
      },
      requestedWith: 'crm',
    });
  });

  it('gestor acessa /producao/ramos-internos (e atalho /ramos-internos), edita ramo existente, adiciona novo e salva', async () => {
    window.history.replaceState(null, '', '/ramos-internos');
    let savedPayload: unknown = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.endsWith('/producao/ramos-internos') && method === 'GET') {
        return jsonResponse(RAMOS_INTERNOS_FIXTURE);
      }
      if (url.endsWith('/producao/ramos-internos') && method === 'PUT') {
        savedPayload = typeof init?.body === 'string' ? JSON.parse(init.body) : null;
        return jsonResponse(savedPayload);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Ramos internos' })).toBeInTheDocument();
    await waitFor(() => {
      expect(window.location.pathname).toBe('/producao/ramos-internos');
    });

    // Subnav do gestor exibe ambos os links
    expect(screen.getByRole('link', { name: 'Não vinculados' })).toHaveAttribute(
      'href',
      '/producao/nao-vinculados',
    );
    expect(screen.getByRole('link', { name: 'Ramos internos' })).toHaveAttribute(
      'href',
      '/producao/ramos-internos',
    );

    const salvarBtn = screen.getByRole('button', { name: 'Salvar alterações' });
    expect(salvarBtn).toBeDisabled();

    // Edita ramo 114 (residencial -> demais_re)
    const select114 = await screen.findByLabelText('Produto do ramo 114');
    fireEvent.change(select114, { target: { value: 'demais_re' } });
    expect(salvarBtn).not.toBeDisabled();

    // Valida código duplicado
    const codigoInput = screen.getByLabelText('Código do ramo');
    fireEvent.change(codigoInput, { target: { value: '114' } });
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('O código 114 já está na lista.');

    // Adiciona novo ramo 171 -> residencial
    fireEvent.change(codigoInput, { target: { value: '171' } });
    const novoProdutoSelect = screen.getByLabelText('Produto');
    fireEvent.change(novoProdutoSelect, { target: { value: 'residencial' } });
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }));

    expect(screen.getByLabelText('Produto do ramo 171')).toBeInTheDocument();

    // Salva alterações
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));

    expect(
      await screen.findByText('De-para de ramos internos salvo com sucesso.'),
    ).toBeInTheDocument();
    expect(savedPayload).toEqual([
      { codigo: 114, produto: 'demais_re' },
      { codigo: 171, produto: 'residencial' },
      { codigo: 531, produto: 'auto' },
    ]);
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeDisabled();
  });
});
