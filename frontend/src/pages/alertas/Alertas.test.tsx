import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios.
type Papel = 'gestor' | 'administrativo' | 'comercial';

const ID_ABERTO = 'aaaaaaaa-0000-4000-8000-000000000001';
const ID_VISTO = 'aaaaaaaa-0000-4000-8000-000000000002';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function alerta(id: string, situacao: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    corretor: { id: 'cccccccc-0000-4000-8000-000000000001', nome: `Corretora Fictícia ${id.slice(-1)}` },
    responsavel: { id: 'u-2', nome: 'Comercial Teste' },
    tipo: 'queda_mes_ano_anterior',
    urgencia: 'normal',
    competencia: '2027-03-01',
    vencimento: null,
    marco_dias: null,
    valor_atual: 8000,
    valor_referencia: 10000,
    variacao: -0.2,
    limiar_aplicado: { ativo: true, limiar: 0.2, base_minima: 1000, janela_meses: null, marcos_dias: null },
    situacao,
    motivo: null,
    acao: null,
    gerado_em: '2027-04-10T12:00:00Z',
    ...extra,
  };
}

const LIMIARES = [
  { tipo: 'parada', ativo: true, limiar: null, base_minima: null, janela_meses: 2, marcos_dias: null, atualizado_por: null, atualizado_em: '2027-01-01T00:00:00Z' },
  { tipo: 'queda_mes_ano_anterior', ativo: true, limiar: 0.2, base_minima: 1000, janela_meses: null, marcos_dias: null, atualizado_por: null, atualizado_em: '2027-01-01T00:00:00Z' },
  { tipo: 'sinistralidade_alta', ativo: false, limiar: 0.7, base_minima: 20000, janela_meses: null, marcos_dias: null, atualizado_por: null, atualizado_em: '2027-01-01T00:00:00Z' },
];

interface Opcoes {
  papel: Papel;
  lista?: unknown[];
  resumo?: { por_tipo: Record<string, number>; urgencia_alta: number };
  limiares?: typeof LIMIARES;
  patch?: (body: Record<string, unknown>) => Response;
  put?: (url: string, body: Record<string, unknown>) => Response;
}

function mockApi({ papel, lista, resumo, limiares, patch, put }: Opcoes) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    }
    if (url.endsWith('/alertas/resumo')) return json(resumo ?? { por_tipo: { queda_mes_ano_anterior: 3 }, urgencia_alta: 1 });
    if (url.endsWith('/usuarios/responsaveis')) return json([{ id: 'u-2', nome: 'Comercial Teste' }]);
    if (url.includes('/alertas/limiares/') && method === 'PUT') {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      return put ? put(url, body) : json({ ...LIMIARES[1], ...body });
    }
    if (url.endsWith('/alertas/limiares')) return json(limiares ?? LIMIARES);
    if (url.includes('/alertas/') && method === 'PATCH') {
      return patch ? patch(JSON.parse(String(init?.body)) as Record<string, unknown>) : json(alerta(ID_VISTO, 'tratado'));
    }
    if (url.includes('/alertas?')) {
      const itens = lista ?? [alerta(ID_ABERTO, 'aberto', { urgencia: 'alta', tipo: 'renovacao_valor_alto', vencimento: '2099-01-01', marco_dias: 90 }), alerta(ID_VISTO, 'visto')];
      return json({ itens, total: itens.length });
    }
    return json({});
  });
}

function abrir(opcoes: Opcoes, path = '/alertas') {
  window.history.replaceState(null, '', path);
  const spy = mockApi(opcoes);
  render(<App />);
  return spy;
}

function chamadasLista(spy: ReturnType<typeof mockApi>): string[] {
  return spy.mock.calls.map((c) => String(c[0])).filter((u) => u.includes('/alertas?'));
}

describe('Alertas comerciais (spec 018)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lista com tipo, valor × referência, limiar, selo Urgente e contador no menu', async () => {
    abrir({ papel: 'comercial' });
    expect(await screen.findByText('Corretora Fictícia 1')).toBeInTheDocument();
    const linha = screen.getByText('Corretora Fictícia 2').closest('tr')!;
    expect(within(linha).getByText('Queda contra o mesmo mês do ano anterior')).toBeInTheDocument();
    expect(linha.textContent).toContain('R$');
    expect(linha.textContent).toContain('queda ≥ 20%');
    expect(screen.getByText('Urgente')).toBeInTheDocument();
    const menu = within(screen.getByRole('navigation', { name: 'Seções do sistema' })).getByRole('link', { name: /Alertas/ });
    expect(menu).toHaveAttribute('aria-current', 'page');
    await waitFor(() => expect(screen.getByLabelText('3 abertos, 1 urgentes')).toBeInTheDocument());
  });

  it('envia os filtros à API e mostra o de responsável só para a gestão', async () => {
    const spy = abrir({ papel: 'gestor' });
    await screen.findByText('Corretora Fictícia 1');
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'parada' } });
    fireEvent.change(screen.getByLabelText('Urgência'), { target: { value: 'alta' } });
    fireEvent.change(screen.getByLabelText('Competência'), { target: { value: '2027-03' } });
    await screen.findByLabelText('Responsável');
    await waitFor(() => expect(screen.getByRole('option', { name: 'Comercial Teste' })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Responsável'), { target: { value: 'u-2' } });
    await waitFor(() => {
      const ultima = new URL(chamadasLista(spy).at(-1)!, 'http://x').searchParams;
      expect(ultima.get('situacao')).toBe('aberto');
      expect(ultima.get('tipo')).toBe('parada');
      expect(ultima.get('urgencia')).toBe('alta');
      expect(ultima.get('competencia')).toBe('2027-03-01');
      expect(ultima.get('responsavel_id')).toBe('u-2');
    });
  });

  it('comercial não vê o filtro de responsável', async () => {
    abrir({ papel: 'comercial' });
    await screen.findByText('Corretora Fictícia 1');
    expect(screen.queryByLabelText('Responsável')).not.toBeInTheDocument();
  });

  it('administrativo só lê: sem botões de ação', async () => {
    abrir({ papel: 'administrativo' });
    await screen.findByText('Corretora Fictícia 1');
    expect(screen.queryByRole('button', { name: 'Visto' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tratado' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Descartar' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Responsável')).toBeInTheDocument();
  });

  it('Visto envia PATCH e recarrega a lista', async () => {
    const patch = vi.fn(() => json(alerta(ID_ABERTO, 'visto')));
    const spy = abrir({ papel: 'comercial', patch });
    await screen.findByText('Corretora Fictícia 1');
    const antes = chamadasLista(spy).length;
    fireEvent.click(screen.getByRole('button', { name: 'Visto' }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith({ situacao: 'visto' }));
    await waitFor(() => expect(chamadasLista(spy).length).toBeGreaterThan(antes));
  });

  it('Tratado exige a ação e envia o código escolhido', async () => {
    const patch = vi.fn(() => json(alerta(ID_VISTO, 'tratado')));
    abrir({ papel: 'comercial', patch });
    await screen.findByText('Corretora Fictícia 2');
    fireEvent.click(screen.getByRole('button', { name: 'Tratado' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByText('Informe a ação realizada.')).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
    fireEvent.change(within(dialogo).getByLabelText('Ação realizada'), { target: { value: 'enviou_proposta' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith({ situacao: 'tratado', acao: 'enviou_proposta' }));
  });

  it('Descartar exige o motivo do catálogo e mostra 409/422 no campo', async () => {
    const respostas = [json({ detail: 'transição inválida' }, 409), json({ detail: [{ loc: ['body', 'motivo'], msg: 'x' }] }, 422)];
    const patch = vi.fn(() => respostas.shift()!);
    abrir({ papel: 'gestor', patch });
    await screen.findByText('Corretora Fictícia 2');
    fireEvent.click(screen.getByRole('button', { name: 'Descartar' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByText('Informe o motivo do descarte.')).toBeInTheDocument();
    const campo = within(dialogo).getByLabelText('Motivo do descarte');
    expect(within(campo).getAllByRole('option').map((o) => o.getAttribute('value'))).toEqual([
      '', 'sazonal', 'ja_em_tratativa', 'corretora_encerrada', 'dado_errado', 'outro',
    ]);
    fireEvent.change(campo, { target: { value: 'sazonal' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByText(/mudou de situação/)).toBeInTheDocument();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByText('Escolha motivo válido.')).toBeInTheDocument();
    expect(patch).toHaveBeenNthCalledWith(1, { situacao: 'descartado', motivo: 'sazonal' });
  });

  it('estado vazio da carteira', async () => {
    abrir({ papel: 'comercial', lista: [] });
    expect(await screen.findByText('Nenhum alerta na sua carteira')).toBeInTheDocument();
  });

  it('erro ao carregar lista não mostra falso estado vazio', async () => {
    window.history.replaceState(null, '', '/alertas');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: 'comercial' });
      }
      if (url.endsWith('/alertas/resumo')) return json({ detail: 'erro' }, 500);
      if (url.includes('/alertas?')) return json({ detail: 'erro' }, 500);
      return json({});
    });
    render(<App />);
    expect(await screen.findByText('Não foi possível carregar os alertas.')).toBeInTheDocument();
    expect(screen.queryByText('Nenhum alerta na sua carteira')).not.toBeInTheDocument();
  });

  it('limiares: gestor edita e salva em fração; tipo sem fonte aparece desligado', async () => {
    const put = vi.fn((_u: string, b: Record<string, unknown>) => json({ ...LIMIARES[1], ...b }));
    abrir({ papel: 'gestor', put }, '/alertas/limiares');
    const card = (await screen.findByRole('heading', { name: 'Queda contra o mesmo mês do ano anterior' })).closest('form')!;
    fireEvent.change(within(card).getByLabelText('Limiar (%)'), { target: { value: '25' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(put).toHaveBeenCalled());
    expect(put.mock.calls[0]![0]).toContain('/alertas/limiares/queda_mes_ano_anterior');
    expect(put.mock.calls[0]![1]).toEqual({ ativo: true, limiar: 0.25, base_minima: 1000 });
    expect(screen.getByText('Aguardando relatório do Bradesco')).toBeInTheDocument();
  });

  it('limiares: demais papéis só leem', async () => {
    abrir({ papel: 'comercial' }, '/alertas/limiares');
    await screen.findByRole('heading', { name: 'Corretora parada' });
    expect(screen.queryByRole('button', { name: 'Salvar' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Janela (meses sem produção)')).toBeDisabled();
  });

  it('atalho de quedas separa os 2 tipos quando ambos têm alertas e mantém número e filtro alinhados', async () => {
    const spy = abrir({
      papel: 'gestor',
      resumo: { por_tipo: { queda_mes_ano_anterior: 1, queda_acumulado_ano: 2 }, urgencia_alta: 0 },
    });
    expect(await screen.findByRole('heading', { name: '3 quedas de produção' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Ver no mês (1)' }));
    await waitFor(() => {
      const params = new URL(chamadasLista(spy).at(-1)!, 'http://x').searchParams;
      expect(params.get('tipo')).toBe('queda_mes_ano_anterior');
    });

    fireEvent.click(screen.getByRole('button', { name: 'Ver acumulado (2)' }));
    await waitFor(() => {
      const params = new URL(chamadasLista(spy).at(-1)!, 'http://x').searchParams;
      expect(params.get('tipo')).toBe('queda_acumulado_ano');
    });
  });

  it('atalho tira mês e responsável, para a lista bater com o número do botão', async () => {
    const spy = abrir({ papel: 'gestor', resumo: { por_tipo: { parada: 2 }, urgencia_alta: 0 } });
    await screen.findByRole('option', { name: 'Comercial Teste' });
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'parada' } });
    fireEvent.change(screen.getByLabelText('Competência'), { target: { value: '2027-03' } });
    fireEvent.change(screen.getByLabelText('Responsável'), { target: { value: 'u-2' } });
    await waitFor(() => expect(chamadasLista(spy).at(-1)).toContain('responsavel_id=u-2'));

    fireEvent.click(screen.getByRole('button', { name: 'Ver paradas' }));
    await waitFor(() => {
      const params = new URL(chamadasLista(spy).at(-1)!, 'http://x').searchParams;
      expect(params.get('tipo')).toBe('parada');
      expect(params.get('competencia')).toBeNull();
      expect(params.get('responsavel_id')).toBeNull();
    });
  });

  it('atalho de quedas com um único tipo ativo mantém botão único batendo com o total', async () => {
    const spy = abrir({
      papel: 'comercial',
      resumo: { por_tipo: { queda_acumulado_ano: 2 }, urgencia_alta: 0 },
    });
    expect(await screen.findByRole('heading', { name: '2 quedas de produção' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Ver quedas' }));
    await waitFor(() => {
      const params = new URL(chamadasLista(spy).at(-1)!, 'http://x').searchParams;
      expect(params.get('tipo')).toBe('queda_acumulado_ano');
    });
  });

  it('limiares: regra com fonte desligada vai para seção "Regras desligadas" ao salvar', async () => {
    const put = vi.fn((_u: string, b: Record<string, unknown>) =>
      json({ ...LIMIARES[0], ...b, atualizado_em: '2027-02-01T00:00:00Z' }),
    );
    abrir({ papel: 'gestor', put }, '/alertas/limiares');

    const secaoAtivas = (await screen.findByRole('heading', { name: 'Regras ativas na rotina' })).closest('section')!;
    const cardParada = within(secaoAtivas).getByRole('heading', { name: 'Corretora parada' }).closest('form')!;
    expect(screen.queryByRole('heading', { name: 'Regras desligadas' })).not.toBeInTheDocument();

    fireEvent.click(within(cardParada).getByLabelText('Ativo'));
    fireEvent.click(within(cardParada).getByRole('button', { name: 'Salvar' }));

    const secaoDesligadas = (await screen.findByRole('heading', { name: 'Regras desligadas' })).closest('section')!;
    expect(within(secaoDesligadas).getByRole('heading', { name: 'Corretora parada' })).toBeInTheDocument();
    expect(within(secaoDesligadas).getByText('Desligada')).toBeInTheDocument();
    expect(within(secaoDesligadas).getByText('Salvo. Vale a partir do próximo cálculo.')).toBeInTheDocument();
    expect(within(secaoAtivas).queryByRole('heading', { name: 'Corretora parada' })).not.toBeInTheDocument();
  });
});
