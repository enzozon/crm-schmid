import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios (spec 021a).
const EU = { id: 'u-1', nome: 'Editora Teste', email: 'editora@exemplo.test', papel: 'gestor' };
const VIG_ID = 'cccccccc-0000-4000-8000-000000000001';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const config = {
  editor: true,
  codigo_comercial: null,
  pessoas: [
    { id: 'u-1', nome: 'Editora Teste', codigo_comercial: null, comercial_ativo: false, editor_metas_ponto: true },
    { id: 'u-2', nome: 'Comercial Teste', codigo_comercial: 'C01', comercial_ativo: true, editor_metas_ponto: false },
  ],
  seguradoras: [{ codigo: 'excelsior', nome: 'Excelsior' }],
  vigencias: [
    {
      id: VIG_ID,
      tipo: 'ponto',
      usuario_id: 'u-2',
      seguradora_codigo: null,
      produto: null,
      active_from: '2026-12-01',
      active_until: null,
      criado_por: 'u-1',
      criado_em: '2026-12-01T12:00:00Z',
      encerrado_por: null,
      encerrado_em: null,
    },
  ],
  aliases: [],
  datas: [{ chave: 'inicio_programa', valor: '2026-12-01', criado_por: 'u-1', criado_em: '2026-12-01T12:00:00Z' }],
};

function abrir(editor: boolean) {
  window.history.replaceState(null, '', '/metas/configuracao');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) return json(EU);
    if (url.endsWith('/metas/configuracao')) {
      if (init?.method === 'PATCH') return json(config);
      return editor ? json(config) : json({ detail: 'Sem acesso às metas' }, 403);
    }
    if (url.endsWith('/ponto/participantes')) return json([]);
    return json([]);
  });
  render(<App />);
  return spy;
}

function patchDe(spy: ReturnType<typeof abrir>): Record<string, unknown> | undefined {
  const c = spy.mock.calls.find(([, i]) => i?.method === 'PATCH');
  return c ? (JSON.parse(String(c[1]?.body)) as Record<string, unknown>) : undefined;
}

describe('Configuração de metas e ponto (spec 021a)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('não editor (403) não vê o menu e a URL direta mostra acesso restrito', async () => {
    abrir(false);
    expect(await screen.findByText('Só o editor de metas e ponto')).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).queryByRole('link', { name: 'Configuração' })).not.toBeInTheDocument();
  });

  it('editor inclui vigência de acumulado e encerra a de ponto', async () => {
    const spy = abrir(true);
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText('Comercial Teste')).toBeInTheDocument();
    expect(within(tabela).getByText('em aberto')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Pessoa'), { target: { value: 'u-2' } });
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'acumulado' } });
    fireEvent.change(screen.getByLabelText('De'), { target: { value: '2027-01-01' } });
    fireEvent.click(screen.getByRole('button', { name: 'Incluir' }));
    expect(await screen.findByText('Escolha a seguradora.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Seguradora'), { target: { value: 'excelsior' } });
    fireEvent.click(screen.getByRole('button', { name: 'Incluir' }));
    await waitFor(() => expect(patchDe(spy)).toBeDefined());
    expect(patchDe(spy)).toEqual({
      vigencias_novas: [
        { tipo: 'acumulado', usuario_id: 'u-2', seguradora_codigo: 'excelsior', produto: null, active_from: '2027-01-01', active_until: null },
      ],
    });
    expect(await screen.findByText('Vigência incluída.')).toBeInTheDocument();

    spy.mockClear();
    fireEvent.change(screen.getByLabelText('Fim da vigência de Comercial Teste'), { target: { value: '2026-12-31' } });
    fireEvent.click(screen.getByRole('button', { name: 'Encerrar' }));
    await waitFor(() => expect(patchDe(spy)).toEqual({ vigencias_encerrar: [{ id: VIG_ID, active_until: '2026-12-31' }] }));
  });

  it('filtra pessoas com comercial_ativo em Acumulado/Produto e exibe erro do servidor no formulário', async () => {
    window.history.replaceState(null, '', '/metas/configuracao');
    let respostaPatch = json({ detail: 'Essa pessoa não está como comercial ativa nas metas' }, 422);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return json(EU);
      if (url.endsWith('/metas/configuracao')) {
        if (init?.method === 'PATCH') return respostaPatch;
        return json(config);
      }
      return json([]);
    });

    render(<App />);
    const selectPessoa = (await screen.findByLabelText('Pessoa')) as HTMLSelectElement;
    expect(within(selectPessoa).getByRole('option', { name: 'Editora Teste' })).toBeInTheDocument();
    expect(within(selectPessoa).getByRole('option', { name: 'Comercial Teste (C01)' })).toBeInTheDocument();

    fireEvent.change(selectPessoa, { target: { value: 'u-1' } });
    expect(selectPessoa.value).toBe('u-1');

    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'acumulado' } });
    expect(within(selectPessoa).queryByRole('option', { name: 'Editora Teste' })).not.toBeInTheDocument();
    expect(selectPessoa.value).toBe('');

    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'produto' } });
    expect(within(selectPessoa).queryByRole('option', { name: 'Editora Teste' })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'acumulado' } });
    fireEvent.change(selectPessoa, { target: { value: 'u-2' } });
    fireEvent.change(screen.getByLabelText('Seguradora'), { target: { value: 'excelsior' } });
    fireEvent.change(screen.getByLabelText('De'), { target: { value: '2026-12-01' } });
    fireEvent.click(screen.getByRole('button', { name: 'Incluir' }));

    const form = selectPessoa.closest('form');
    expect(form).not.toBeNull();
    await waitFor(() => {
      expect(within(form!).getByRole('alert')).toHaveTextContent(
        'Essa pessoa não está como comercial ativa nas metas',
      );
    });
    expect(screen.getAllByRole('alert')).toHaveLength(2);
    expect(selectPessoa.value).toBe('u-2');

    respostaPatch = json({ detail: 'Já existe vigência nesse período' }, 409);
    fireEvent.click(screen.getByRole('button', { name: 'Incluir' }));
    await waitFor(() => {
      expect(within(form!).getByRole('alert')).toHaveTextContent('Já existe vigência nesse período');
    });
    expect(screen.getAllByRole('alert')).toHaveLength(2);
  });

  it('usa layout em bloco móvel com rótulos e ações visíveis no celular', async () => {
    abrir(true);
    const tabela = await screen.findByRole('table');
    expect(tabela).toHaveClass('tabela-bloco-movel');
    const celulas = within(tabela).getAllByRole('cell');
    expect(celulas.map((c) => c.getAttribute('data-rotulo'))).toEqual([
      'Pessoa',
      'Tipo',
      'Seguradora',
      'Produto',
      'De',
      'Até',
      'Encerrar em',
    ]);
    expect(celulas[6]).toHaveClass('bloco-acoes');
    expect(within(celulas[6]!).getByLabelText('Fim da vigência de Comercial Teste')).toBeInTheDocument();
    expect(within(celulas[6]!).getByRole('button', { name: 'Encerrar' })).toBeInTheDocument();
  });
});
