import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { centavos } from './api';

// Só dados fictícios (spec 021b).
const EU = { id: 'u-2', nome: 'Comercial Teste', email: 'comercial@exemplo.test', papel: 'comercial' };
const META_ID = 'aaaaaaaa-0000-4000-8000-000000000001';
const DESAFIO_ID = 'bbbbbbbb-0000-4000-8000-000000000001';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function config(editor: boolean) {
  return {
    editor,
    codigo_comercial: editor ? null : 'C01',
    pessoas: [],
    seguradoras: [{ codigo: 'excelsior', nome: 'Excelsior' }],
    vigencias: [],
    aliases: [],
    datas: [],
  };
}

function linha(id: string, nome: string, comissao: number | null) {
  return {
    usuario_id: id,
    nome,
    realizado: 1234567,
    comissao,
    seguradoras: [
      {
        seguradora_codigo: 'excelsior',
        meta_id: META_ID,
        mensal: 10000000,
        alvo: 10000000,
        realizado: 1234567,
        percentual: '12.34',
        percentual_barra: '12.34',
        cor: 'vermelho',
        produtos: { auto: 1234567 },
      },
    ],
    desafios: [{ id: DESAFIO_ID, tipo: 'contact', starts_on: '2026-12-01', ends_on: '2026-12-15', alvo: 20, realizado: 3 }],
    atividades_periodo: { contact: 3 },
    recorrencias: [
      { tipo: 'contact', inicio: '2026-12-10', alvo: 10, realizado: 2 },
      { tipo: 'visit', inicio: '2026-12-07', alvo: 5, realizado: 1 },
    ],
  };
}

function relatorio(linhas: unknown[]) {
  return { competencia: '2026-12-01', data: '2026-12-10', estado: 'Aberto', linhas };
}

function abrir(caminho: string, perfil: 'comercial' | 'editor' | 'sem') {
  window.history.replaceState(null, '', caminho);
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const metodo = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) return json(perfil === 'editor' ? { ...EU, id: 'u-1', papel: 'gestor' } : EU);
    if (url.endsWith('/metas/configuracao')) {
      return perfil === 'sem' ? json({ detail: 'Sem acesso às metas' }, 403) : json(config(perfil === 'editor'));
    }
    if (url.endsWith('/ponto/participantes')) return json([]);
    if (metodo !== 'GET' && url.includes('/metas/')) return json({ id: 'dddddddd-0000-4000-8000-000000000001' });
    if (/\/metas\/(minhas|equipe|historico|relatorio)/.test(url)) {
      if (perfil === 'sem') return json({ detail: 'Sem acesso às metas' }, 403);
      return json(
        relatorio(
          perfil === 'editor'
            ? [linha('u-2', 'Comercial Teste', 18518), linha('u-3', 'Outra Comercial', 0)]
            : [linha('u-2', 'Comercial Teste', 18518)],
        ),
      );
    }
    return json([]);
  });
  render(<App />);
  return spy;
}

function chamada(spy: ReturnType<typeof abrir>, metodo: string, trecho: string) {
  const c = spy.mock.calls.find(([u, i]) => i?.method === metodo && String(u).includes(trecho));
  return c ? { url: String(c[0]), body: c[1]?.body ? (JSON.parse(String(c[1].body)) as unknown) : undefined } : undefined;
}

describe('centavos', () => {
  it('lê reais no formato brasileiro sem arredondar com float', () => {
    expect(centavos('1.234,56')).toBe(123456);
    expect(centavos('150000')).toBe(15000000);
    expect(centavos('10,5')).toBe(1050);
    expect(centavos('1,005')).toBeNull();
    expect(centavos('abc')).toBeNull();
  });
});

describe('Telas de metas (spec 021b)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('sem vínculo (403) não vê os itens de metas e a URL direta mostra sem acesso', async () => {
    abrir('/metas/equipe', 'sem');
    expect(await screen.findByText('Sem acesso às metas')).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).queryByRole('link', { name: 'Equipe' })).not.toBeInTheDocument();
  });

  it('comercial vê o próprio resultado, registra e desfaz atividade e ajusta a própria meta', async () => {
    const spy = abrir('/metas', 'comercial');
    const card = await screen.findByRole('region', { name: 'Comercial Teste' });
    expect(within(card).getByText('R$ 185,18')).toBeInTheDocument();
    expect(within(card).getByText('12,34%')).toBeInTheDocument();
    expect(within(card).getByText('2 de 10')).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).getByRole('link', { name: 'Importar vendas' })).toBeInTheDocument();
    expect(within(nav).queryByRole('link', { name: 'Configuração' })).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/metas/minhas?periodo=mes'))).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Registrar' }));
    expect(await screen.findByText('Informe a corretora.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Corretora'), { target: { value: 'Corretora Fictícia' } });
    fireEvent.change(screen.getByLabelText('Desafio'), { target: { value: DESAFIO_ID } });
    fireEvent.click(screen.getByRole('button', { name: 'Registrar' }));
    await waitFor(() => expect(chamada(spy, 'POST', '/metas/atividades')).toBeDefined());
    expect(chamada(spy, 'POST', '/metas/atividades')?.body).toMatchObject({
      tipo: 'contact',
      corretora: 'Corretora Fictícia',
      desafio_id: DESAFIO_ID,
      observacao: null,
    });
    fireEvent.click(await screen.findByRole('button', { name: /^Desfazer Contato/ }));
    await waitFor(() => expect(chamada(spy, 'DELETE', '/metas/atividades/dddddddd')).toBeDefined());

    expect(screen.queryByRole('button', { name: /Inativar meta/ })).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Editar meta Excelsior de Comercial Teste' }));
    fireEvent.change(screen.getByLabelText('Meta mensal (R$)'), { target: { value: '120.000,00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() =>
      expect(chamada(spy, 'PATCH', `/metas/metas/${META_ID}`)?.body).toEqual({ competencia: '2026-12-01', mensal: 12000000 }),
    );
    expect(await screen.findByText('Meta atualizada.')).toBeInTheDocument();
  });

  it('editor na equipe cria meta e desafio e cancela desafio; comissão do colega nula não aparece', async () => {
    const spy = abrir('/metas/equipe', 'editor');
    const outra = await screen.findByRole('region', { name: 'Outra Comercial' });
    expect(within(outra).getByText('Comissão de metas (mês)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Registrar' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Nova meta para Comercial Teste' }));
    fireEvent.change(screen.getByLabelText('Meta mensal (R$)'), { target: { value: '50.000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText('Escolha a seguradora.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Seguradora'), { target: { value: 'excelsior' } });
    fireEvent.change(screen.getByLabelText('Divisor (dias)'), { target: { value: '22' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() =>
      expect(chamada(spy, 'POST', '/metas/metas')?.body).toEqual({
        usuario_id: 'u-2',
        competencia: '2026-12-01',
        seguradora_codigo: 'excelsior',
        mensal: 5000000,
        divisor: 22,
      }),
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Novo desafio para Outra Comercial' }));
    fireEvent.change(screen.getByLabelText('Início'), { target: { value: '2026-12-10' } });
    fireEvent.change(screen.getByLabelText('Fim'), { target: { value: '2026-12-20' } });
    fireEvent.change(screen.getByLabelText('Alvo (R$)'), { target: { value: '10.000,00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() =>
      expect(chamada(spy, 'POST', '/metas/desafios')?.body).toEqual({
        usuario_id: 'u-3',
        tipo: 'sale',
        starts_on: '2026-12-10',
        ends_on: '2026-12-20',
        alvo: 1000000,
      }),
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar desafio de Comercial Teste de 01/12/2026' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }));
    await waitFor(() => expect(chamada(spy, 'DELETE', `/metas/desafios/${DESAFIO_ID}`)).toBeDefined());
  });

  it('comercial na equipe vê comissão só na própria linha', async () => {
    window.history.replaceState(null, '', '/metas/equipe');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return json(EU);
      if (url.endsWith('/metas/configuracao')) return json(config(false));
      if (url.includes('/metas/equipe'))
        return json(relatorio([linha('u-2', 'Comercial Teste', 18518), linha('u-3', 'Outra Comercial', null)]));
      return json([]);
    });
    render(<App />);
    const outra = await screen.findByRole('region', { name: 'Outra Comercial' });
    expect(within(outra).queryByText('Comissão de metas (mês)')).not.toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Comercial Teste' })).getByText('Comissão de metas (mês)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Nova meta/ })).not.toBeInTheDocument();
  });

  it('erro ao salvar aparece dentro do modal', async () => {
    window.history.replaceState(null, '', '/metas/equipe');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return json({ ...EU, id: 'u-1', papel: 'gestor' });
      if (url.endsWith('/metas/configuracao')) return json(config(true));
      if (init?.method === 'DELETE') return json({ detail: 'Competência fechada' }, 409);
      if (url.includes('/metas/equipe')) return json(relatorio([linha('u-2', 'Comercial Teste', 18518)]));
      return json([]);
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Inativar meta Excelsior de Comercial Teste' }));
    const dialogo = screen.getByRole('dialog', { name: 'Inativar meta de Comercial Teste' });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent('Competência fechada');
  });
});
