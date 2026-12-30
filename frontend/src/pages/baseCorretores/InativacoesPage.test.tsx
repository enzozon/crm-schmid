import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios.
const PEDIDO = {
  id: 'aaaaaaaa-0000-4000-8000-000000000001',
  corretor_id: 'bbbbbbbb-0000-4000-8000-000000000001',
  corretor_nome: 'Alfa Corretora Fictícia',
  etapa: 'ativo',
  motivo: 'Receita: BAIXADA',
  seguradoras: [],
  data_pedido: '2026-12-20',
  status: 'pendente',
  criado_por_nome: 'Gestora',
  decidido_por_nome: null,
  decidido_em: null,
  motivo_decisao: null,
};

const SEGUNDO_PEDIDO = {
  ...PEDIDO,
  id: 'aaaaaaaa-0000-4000-8000-000000000002',
  corretor_id: 'bbbbbbbb-0000-4000-8000-000000000002',
  corretor_nome: 'Beta Corretora Fictícia',
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function abrir(papel: string, decisao: () => Response = () => new Response(null, { status: 204 })) {
  window.history.replaceState(null, '', '/base-corretores/inativacoes');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Pessoa', email: 'p@exemplo.test', papel });
    if (url.endsWith('/decisao')) return decisao();
    if (url.endsWith('/base-corretores/inativacoes?status=pendente')) return json([PEDIDO]);
    if (url.includes('/base-corretores/inativacoes')) return json([]);
    return json({ detail: 'proibido' }, 403);
  });
  render(<App />);
  return spy;
}

const corpos = (spy: ReturnType<typeof abrir>) =>
  spy.mock.calls.filter(([u]) => String(u).endsWith('/decisao')).map(([, i]) => JSON.parse(String(i?.body)) as unknown);

describe('InativacoesPage (/base-corretores/inativacoes)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('gestor recusa só com motivo', async () => {
    const spy = abrir('gestor');
    fireEvent.click(await screen.findByRole('button', { name: 'Recusar Alfa Corretora Fictícia' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar recusa' }));
    expect(await within(dialogo).findByText('Informe o motivo da recusa.')).toBeInTheDocument();
    expect(corpos(spy)).toEqual([]);
    fireEvent.change(within(dialogo).getByLabelText('Motivo da recusa'), { target: { value: 'Voltou a operar' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar recusa' }));
    await waitFor(() => expect(corpos(spy)).toEqual([{ decisao: 'rejeitada', motivo: 'Voltou a operar' }]));
    expect(await screen.findByText('Solicitação recusada.')).toBeInTheDocument();
  });

  it('gestor aprova e vê o conflito quando outra pessoa já decidiu', async () => {
    const spy = abrir('gestor', () => json({ detail: 'ja_resolvido' }, 409));
    fireEvent.click(await screen.findByRole('button', { name: 'Aprovar Alfa Corretora Fictícia' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar aprovação' }));
    expect(await within(dialogo).findByText('Este item já foi decidido.')).toBeInTheDocument();
    expect(corpos(spy)).toEqual([{ decisao: 'aprovada', motivo: null }]);
  });

  it('comercial só lê e não dispara consulta extra do contador da aba', async () => {
    const spy = abrir('comercial');
    expect(await screen.findByText('Alfa Corretora Fictícia')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Aprovar|Recusar/ })).not.toBeInTheDocument();
    const subnav = screen.getByRole('navigation', { name: 'Navegação da Base de Corretores' });
    expect(within(subnav).getByRole('link', { name: 'Inativações' })).toBeInTheDocument();
    expect(
      spy.mock.calls.filter(([u]) => String(u).endsWith('/base-corretores/inativacoes?status=pendente')),
    ).toHaveLength(1);
  });

  it('mostra contador acessível na aba e atualiza depois de aprovar e recusar', async () => {
    let pendentes = [PEDIDO, SEGUNDO_PEDIDO];
    window.history.replaceState(null, '', '/base-corretores/inativacoes');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Pessoa', email: 'p@exemplo.test', papel: 'gestor' });
      if (url.endsWith('/decisao')) {
        const id = url.split('/').slice(-2)[0];
        pendentes = pendentes.filter((p) => p.id !== id);
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/base-corretores/inativacoes?status=pendente')) return json(pendentes);
      return json([]);
    });

    render(<App />);

    const subnav = await screen.findByRole('navigation', { name: 'Navegação da Base de Corretores' });
    expect(await within(subnav).findByRole('link', { name: 'Inativações, 2 pendentes' })).toHaveTextContent('2');

    fireEvent.click(await screen.findByRole('button', { name: 'Aprovar Alfa Corretora Fictícia' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Confirmar aprovação' }));

    expect(await within(subnav).findByRole('link', { name: 'Inativações, 1 pendente' })).toHaveTextContent('1');

    fireEvent.click(await screen.findByRole('button', { name: 'Recusar Beta Corretora Fictícia' }));
    const dialogoRecusa = await screen.findByRole('dialog');
    fireEvent.change(within(dialogoRecusa).getByLabelText('Motivo da recusa'), { target: { value: 'Regularizada' } });
    fireEvent.click(within(dialogoRecusa).getByRole('button', { name: 'Confirmar recusa' }));

    const abaFinal = await within(subnav).findByRole('link', { name: 'Inativações' });
    expect(abaFinal).not.toHaveTextContent('1');
  });

  it('não mostra contador na aba quando a consulta do subnav retorna erro ou zero', async () => {
    window.history.replaceState(null, '', '/base-corretores/inativacoes');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Pessoa', email: 'p@exemplo.test', papel: 'gestor' });
      if (url.endsWith('/base-corretores/inativacoes?status=pendente')) return json({ detail: 'erro' }, 500);
      return json([]);
    });

    render(<App />);

    const subnav = await screen.findByRole('navigation', { name: 'Navegação da Base de Corretores' });
    await screen.findByText('Não foi possível carregar as solicitações.');
    expect(within(subnav).getByRole('link', { name: 'Inativações' })).toHaveTextContent('Inativações');
  });

  it('usa layout em bloco móvel com rótulos e ações na tabela', async () => {
    abrir('gestor');
    const tabela = await screen.findByRole('table');
    expect(tabela).toHaveClass('tabela-bloco-movel');
    const linha = (await screen.findByText('Alfa Corretora Fictícia')).closest('tr')!;
    const celulas = within(linha).getAllByRole('cell');
    expect(celulas.map((c) => c.getAttribute('data-rotulo'))).toEqual([
      'Corretora',
      'Motivo',
      'Pedido em',
      'Pedido por',
      null,
    ]);
    expect(celulas[4]).toHaveClass('col-acoes', 'bloco-acoes');
  });
});
