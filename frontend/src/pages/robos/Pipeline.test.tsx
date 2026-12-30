import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EtapaPedido, ItemFila } from './api';
import { ApiDeTeste, itemFila, json } from './apiDeTeste';
import { lerParametrosPipeline } from './PipelinePage';

// Pipeline de etapas (spec 037). Apenas dados fictícios.
let api: ApiDeTeste;

const pedido = (n: number, etapa: EtapaPedido, extra: Partial<ItemFila> = {}) =>
  itemFila({
    par_id: `par-${n}`,
    pedido_id: `ped-${n}`,
    protocolo: `CAD-${String(n).padStart(4, '0')}`,
    corretora: `Corretora ${n}`,
    etapa,
    ...extra,
  });

const coluna = (nome: RegExp) => screen.findByRole('region', { name: nome });
const total = (col: HTMLElement) => Number(col.querySelector('.pipe-total')?.textContent);

/** Simula a tela estreita; devolve o matchMedia original no afterEach. */
function telaEstreita() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('max-width'),
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}

beforeEach(() => {
  api = new ApiDeTeste();
  api.filas.excelsior = [pedido(1, 'falta_dado'), pedido(2, 'pronto'), pedido(3, 'previa')];
  api.filas.suhai = [pedido(4, 'pronto'), pedido(5, 'esperando')];
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

describe('Pipeline /robos/pedidos', () => {
  it('mostra as 4 colunas na ordem, e a soma delas é o total da fila', async () => {
    api.montar('gestor', '/robos/pedidos?robo=todos&etapa=pronto');
    await screen.findByText('Corretora 1');
    const colunas = screen.getAllByRole('region').filter((r) => r.classList.contains('pipe-coluna'));
    expect(colunas.map((c) => within(c).getByRole('heading', { level: 2 }).textContent)).toEqual([
      'Falta dado ou documento',
      'Pronto para disparar',
      'Prévia para aprovar',
      'Esperando a seguradora',
    ]);
    expect(colunas.map(total)).toEqual([1, 2, 1, 1]);
    expect(screen.getByText('5 pedidos na fila')).toBeInTheDocument();
  });

  it('a etapa do endereço recebe o foco e fica destacada', async () => {
    api.montar('gestor', '/robos/pedidos?robo=excelsior&etapa=previa');
    const previa = await coluna(/Prévia para aprovar/);
    await waitFor(() => expect(previa).toHaveFocus());
    expect(previa).toHaveAttribute('aria-current', 'true');
    expect(await coluna(/Pronto para disparar/)).not.toHaveAttribute('aria-current');
  });

  it('na visão "todos" mostra o nome do robô; com um robô só, não', async () => {
    api.montar('gestor', '/robos/pedidos?robo=todos');
    const card = (await screen.findByText('Corretora 4')).closest('article')!;
    expect(within(card).getByText('Suhai')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Suhai/ }));
    expect(window.location.search).toBe('?robo=suhai&etapa=falta_dado');
    expect(screen.queryByText('Corretora 1')).toBeNull();
    const cardSuhai = screen.getByText('Corretora 4').closest('article')!;
    expect(within(cardSuhai).queryByText('Suhai')).toBeNull();
    expect(screen.getByText('2 pedidos na fila')).toBeInTheDocument();
  });

  it.each([
    ['?robo=inexistente&etapa=outra', 'todos', 'falta_dado'],
    ['?robo=canario&etapa=pronto', 'todos', 'pronto'],
    ['', 'todos', 'falta_dado'],
    ['?robo=toString&etapa=__proto__', 'todos', 'falta_dado'],
    ['?robo=mapfre&etapa=esperando', 'mapfre', 'esperando'],
  ])('parâmetro "%s" vira %s e %s', (search, robo, etapa) => {
    expect(lerParametrosPipeline(search)).toEqual({ robo, etapa });
  });

  it('clicar na etapa do Painel abre o pipeline certo e o voltar retorna ao Painel', async () => {
    api.cartoes = api.cartoes.map((c) =>
      (c as { robo: string }).robo === 'excelsior'
        ? { ...(c as object), etapas: { falta_dado: 1, pronto: 1, previa: 1, esperando: 0 } }
        : c,
    );
    api.montar('gestor', '/robos');
    const card = (await screen.findByRole('heading', { name: 'Excelsior', level: 3 })).closest('article')!;
    fireEvent.click(within(card).getByRole('link', { name: /1\s*Pronto para disparar/ }));
    expect(window.location.pathname + window.location.search).toBe(
      '/robos/pedidos?robo=excelsior&etapa=pronto',
    );
    await waitFor(async () => expect(await coluna(/Pronto para disparar/)).toHaveFocus());
    // trocar de robô substitui o endereço: o voltar continua levando à tela anterior
    fireEvent.click(screen.getByRole('button', { name: /^Todos/ }));
    act(() => window.history.back());
    expect(await screen.findByRole('heading', { name: 'Robôs' })).toBeInTheDocument();
  });

  it('robô que falha mostra erro com Tentar de novo, sem derrubar os outros', async () => {
    api.falhas['/robos/suhai/fila'] = 500;
    api.montar('gestor', '/robos/pedidos');
    expect(await screen.findByText('Corretora 1')).toBeInTheDocument();
    const alerta = screen.getByRole('alert');
    expect(alerta).toHaveTextContent('Suhai');
    delete api.falhas['/robos/suhai/fila'];
    fireEvent.click(within(alerta).getByRole('button', { name: 'Tentar de novo' }));
    expect(await screen.findByText('Corretora 4')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('coluna sem pedido diz que está vazia; carregando aparece antes', async () => {
    api.montar('gestor', '/robos/pedidos?robo=suhai');
    // findBy já falha se não achar; conferir de novo depois do await corre com a chegada dos dados
    await screen.findByRole('status', { name: 'Carregando pedidos' });
    await screen.findByText('Corretora 4');
    const falta = await coluna(/Falta dado ou documento/);
    expect(within(falta).getByText('Nenhum pedido nesta etapa agora.')).toBeInTheDocument();
  });

  it('no celular mostra uma coluna por vez, com abas que respondem ao teclado', async () => {
    telaEstreita();
    api.montar('gestor', '/robos/pedidos?robo=excelsior&etapa=pronto');
    expect(await screen.findByText('Corretora 2')).toBeInTheDocument();
    const abas = screen.getAllByRole('tab');
    expect(abas).toHaveLength(4);
    expect(abas[1]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getAllByRole('tabpanel')).toHaveLength(1);
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', abas[1]!.id);
    expect(screen.queryByText('Corretora 1')).toBeNull();

    fireEvent.keyDown(abas[1]!, { key: 'ArrowRight' });
    expect(abas[2]).toHaveAttribute('aria-selected', 'true');
    expect(abas[2]).toHaveFocus();
    expect(window.location.search).toBe('?robo=excelsior&etapa=previa');
    fireEvent.keyDown(abas[2]!, { key: 'End' });
    expect(abas[3]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[3]!, { key: 'ArrowRight' });
    expect(abas[0]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[0]!, { key: 'ArrowLeft' });
    expect(abas[3]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[3]!, { key: 'Home' });
    expect(abas[0]).toHaveAttribute('aria-selected', 'true');
  });

  it('o link gerado vale para o pedido inteiro, sobrevive à troca de robô e só existe em memória', async () => {
    const log = vi.spyOn(console, 'log');
    // o mesmo pedido tem um par em cada seguradora
    api.filas.suhai = [pedido(9, 'falta_dado', { pedido_id: 'ped-1', corretora: 'Corretora 1' })];
    api.montar('gestor', '/robos/pedidos');
    const cards = (await screen.findAllByText('Corretora 1')).map((e) => e.closest('article')!);
    fireEvent.click(within(cards[0]!).getByRole('button', { name: 'Gerar link de completar' }));
    // a confirmação abre só no cartão clicado
    expect(screen.getAllByRole('button', { name: 'Confirmar e gerar link' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar e gerar link' }));
    expect(await screen.findAllByRole('textbox', { name: /Link de completar/ })).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: /^Suhai/ }));
    expect(screen.getByRole('textbox', { name: /Link de completar/ })).toHaveValue(
      'https://portal.exemplo.local/completar/ped-1-token-ficticio',
    );
    for (const lugar of [
      window.location.href,
      JSON.stringify(window.history.state),
      JSON.stringify(localStorage),
      JSON.stringify(sessionStorage),
      JSON.stringify(log.mock.calls),
    ]) {
      expect(lugar ?? '').not.toContain('token-ficticio');
    }
  });

  it('"Ver prévias para aprovar" da janela leva à coluna Prévia e devolve o foco a ela', async () => {
    api.disparar = () => json({ disparados: 1, ignorados: [] }, 202);
    api.montar('gestor', '/robos/pedidos?robo=excelsior&etapa=pronto');
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar Excelsior' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    fireEvent.click(await within(janela).findByRole('button', { name: 'Ver prévias para aprovar' }));
    const previa = await coluna(/Prévia para aprovar/);
    await waitFor(() => expect(previa).toHaveFocus());
    expect(previa).toHaveAttribute('aria-current', 'true');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('robô pausado explica por que não dá para disparar', async () => {
    api.cartoes = api.cartoes.map((c) =>
      (c as { robo: string }).robo === 'excelsior'
        ? { ...(c as object), pausado_motivo: 'Manutenção do portal.' }
        : c,
    );
    api.montar('gestor', '/robos/pedidos?robo=excelsior&etapa=pronto');
    expect(await screen.findByText('Disparo pausado: Manutenção do portal.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Disparar Excelsior' })).toBeNull();
  });

  it('papel comercial vê acesso restrito sem consultar a fila', async () => {
    api.montar('comercial', '/robos/pedidos');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });
});
