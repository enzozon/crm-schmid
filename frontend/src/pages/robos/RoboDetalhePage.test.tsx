import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiDeTeste, cartao, iso, itemFila, json, rodada } from './apiDeTeste';

let api: ApiDeTeste;

const CAPTCHA = {
  titulo: 'Bloqueio por captcha',
  explicacao: 'O portal pediu confirmação visual.',
  acao: 'Conclua o acesso manual e dispare de novo.',
};

beforeEach(() => {
  api = new ApiDeTeste();
  api.cartoes = [cartao('excelsior', { dias_sem_falha: 8 }), cartao('canario'), cartao('backup')];
  api.rodadas.excelsior = [
    rodada({ id: 'r-3', resultado: 'erro', resumo: 'prévia: 1 par, erro', motivo: 'captcha', motivo_info: CAPTCHA, prints: 2 }),
    rodada({ id: 'r-2', terminada_em: iso(60), resultado: 'parcial', resumo: 'envio: 1 par, erro', prints: 1 }),
    rodada({ id: 'r-1', terminada_em: iso(120) }),
  ];
  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => 'blob:http://localhost/print-fake');
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('Página do robô (/robos/:robo)', () => {
  it('mostra carregando, estado, fatos e o diagnóstico da última rodada', async () => {
    api.montar('gestor', '/robos/excelsior');
    expect(await screen.findByRole('status', { name: 'Carregando o robô' })).toBeInTheDocument();
    const topo = await screen.findByRole('region', { name: 'Excelsior' });
    expect(await within(topo).findByText('8 dias')).toBeInTheDocument();
    expect(within(topo).getAllByText('Em dia')).toHaveLength(2);

    const destaque = screen.getByRole('region', { name: 'Última rodada' });
    for (const texto of [
      'Falhou',
      'Não concluiu a prévia de 1 pedido.',
      'O que aconteceu',
      CAPTCHA.titulo,
      'Por quê',
      CAPTCHA.explicacao,
      'O que fazer',
      CAPTCHA.acao,
    ]) {
      expect(within(destaque).getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'Todos os robôs' })).toHaveAttribute('href', '/robos');
  });

  it('amplia o print e navega pelo teclado', async () => {
    api.montar('gestor', '/robos/excelsior');
    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    fireEvent.click(await within(destaque).findByRole('button', { name: 'Ampliar print 1 de 2' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(await within(dialogo).findByRole('heading', { name: 'Print 2 de 2' })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(await within(dialogo).findByRole('heading', { name: 'Print 1 de 2' })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('histórico traz as 3 rodadas e só busca o print ao abrir', async () => {
    api.montar('gestor', '/robos/excelsior');
    const historico = await screen.findByRole('region', { name: 'Histórico' });
    const itens = within(historico).getAllByRole('listitem');
    expect(itens).toHaveLength(3);
    expect(itens[1]).toHaveTextContent('Com ressalva');
    expect(api.total('/rodadas/r-2/prints/1')).toBe(0);
    const bloco = itens[1]?.querySelector('details');
    if (!bloco) throw new Error('rodada sem detalhes');
    bloco.open = true;
    fireEvent(bloco, new Event('toggle'));
    expect(await within(bloco).findByText('O robô não registrou o motivo.')).toBeInTheDocument();
    await waitFor(() => expect(api.total('/rodadas/r-2/prints/1')).toBe(1));
  });

  it('administrativo não vê nem busca print (a API manda 0)', async () => {
    api.rodadas.excelsior = [rodada({ prints: 0 })];
    api.montar('administrativo', '/robos/excelsior');
    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    expect(within(destaque).queryByRole('list', { name: 'Prints da rodada' })).toBeNull();
    expect(api.chamadas.some((c) => c.includes('/prints/'))).toBe(false);
  });

  it('print que não carrega avisa no lugar dele', async () => {
    api.print = (n) => (n === 2 ? new Response(null, { status: 404 }) : new Response(new Blob(['png'])));
    api.montar('gestor', '/robos/excelsior');
    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    expect(await within(destaque).findByRole('alert')).toHaveTextContent('indisponível');
    expect(await within(destaque).findByRole('button', { name: 'Ampliar print 1 de 2' })).toBeInTheDocument();
  });

  it('motivo sem cadastro mostra o código e o que consultar', async () => {
    api.rodadas.excelsior = [rodada({ resultado: 'erro', motivo: 'codigo_novo' })];
    api.montar('gestor', '/robos/excelsior');
    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    expect(within(destaque).getByText('codigo_novo')).toBeInTheDocument();
    expect(within(destaque).getByText('Sem explicação cadastrada.')).toBeInTheDocument();
  });

  it('fila: situação, motivo em português e link para o pedido', async () => {
    api.filas.excelsior = [
      itemFila(),
      itemFila({ par_id: 'p2', pedido_id: 'ped-2', protocolo: 'CAD-0002', situacao: 'bloqueado', motivo: 'sem_aceite' }),
    ];
    api.montar('gestor', '/robos/excelsior');
    const pedidos = await screen.findByRole('region', { name: 'Pedidos deste robô' });
    expect(within(pedidos).getByText('1 pedido espera disparo')).toBeInTheDocument();
    expect(within(pedidos).getByText('Esperando disparo')).toBeInTheDocument();
    expect(within(pedidos).getByText(/Motivo: falta o corretor aceitar o termo da seguradora/)).toBeInTheDocument();
    expect(within(pedidos).getByRole('link', { name: 'Ver pedido CAD-0002' })).toHaveAttribute('href', '/cadastros/pedidos/ped-2');
  });

  it('fila: pedido que voltou a esperar diz por que a última preparação não deu certo', async () => {
    api.filas.excelsior = [
      itemFila({ par_id: 'p2', protocolo: 'CAD-0002', preparo_situacao: 'revisao_manual', preparo_motivo: 'banco_nao_encontrado' }),
      itemFila({ par_id: 'p3', protocolo: 'CAD-0003', preparo_situacao: 'erro', preparo_motivo: null }),
      itemFila({ par_id: 'p4', protocolo: 'CAD-0004', preparo_situacao: 'previa_pronta', preparo_motivo: null }),
      itemFila({ par_id: 'p5', protocolo: 'CAD-0005', situacao: 'na_fila', preparo_situacao: 'pendente' }),
    ];
    api.montar('gestor', '/robos/excelsior');
    const pedidos = await screen.findByRole('region', { name: 'Pedidos deste robô' });
    const item = (protocolo: string) => within(pedidos).getByText(new RegExp(protocolo)).closest('li') as HTMLElement;
    await waitFor(() =>
      expect(item('CAD-0002')).toHaveTextContent('Última tentativa: Banco fora da lista do site'),
    );
    expect(item('CAD-0003')).toHaveTextContent('Última tentativa: o robô não registrou o motivo');
    expect(item('CAD-0004')).not.toHaveTextContent('Última tentativa');
    expect(item('CAD-0005')).not.toHaveTextContent('Última tentativa');
  });

  it('vazio: sem rodadas e sem pedidos; rotina explica que não usa fila', async () => {
    api.rodadas = {};
    api.montar('gestor', '/robos/excelsior');
    expect(await screen.findByRole('heading', { name: 'Ainda sem rodadas' })).toBeInTheDocument();
    expect(screen.getByText('Nenhum pedido esperando por este robô.')).toBeInTheDocument();
  });

  it('cópia de segurança não é disparável e não consulta a fila', async () => {
    api.montar('gestor', '/robos/backup');
    const botao = await screen.findByRole('button', { name: 'Disparar' });
    expect(botao).toBeDisabled();
    expect(botao).toHaveAccessibleDescription('Só roda de madrugada, fora do expediente');
    expect(screen.getByText('Este robô é uma rotina e não trabalha com pedidos.')).toBeInTheDocument();
    expect(api.total('/robos/backup/fila')).toBe(0);
  });

  it('erro em cada bloco, com "Tentar de novo"', async () => {
    api.falhas = { '/robos': 500, '/excelsior/rodadas': 500, '/excelsior/fila': 500 };
    api.montar('gestor', '/robos/excelsior');
    expect(await screen.findByText(/Não foi possível carregar o estado deste robô/)).toBeInTheDocument();
    expect(screen.getByText(/Não foi possível carregar as rodadas/)).toBeInTheDocument();
    expect(screen.getByText(/Não foi possível carregar os pedidos/)).toBeInTheDocument();
    api.falhas = {};
    fireEvent.click(screen.getAllByRole('button', { name: 'Tentar de novo' })[0] as HTMLElement);
    expect(await screen.findByRole('region', { name: 'Última rodada' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('robô com problema oferece disparar de novo e acompanha a cada 5 s', async () => {
    vi.useFakeTimers();
    api.cartoes = [cartao('excelsior', { estado: 'com_erro' })];
    api.disparar = () => {
      api.filas.excelsior = [itemFila({ situacao: 'na_fila' })];
      return json({ disparados: 1, ignorados: [] }, 202);
    };
    api.montar('gestor', '/robos/excelsior');
    await act(async () => void (await vi.advanceTimersByTimeAsync(50)));
    fireEvent.click(screen.getByRole('button', { name: 'Já resolvi, disparar agora' }));
    await act(async () => void (await vi.advanceTimersByTimeAsync(50)));
    expect(api.disparos()).toEqual(['excelsior']);
    expect(screen.getByRole('button', { name: 'Disparar' })).toBeDisabled();
    const antes = api.total('/robos');
    await act(async () => void (await vi.advanceTimersByTimeAsync(5_000)));
    expect(api.total('/robos')).toBe(antes + 1);
  });

  it('robô desconhecido e papel comercial não consultam a API de robôs', async () => {
    api.montar('gestor', '/robos/inexistente');
    expect(await screen.findByRole('heading', { name: 'Robô não encontrado' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('comercial vê acesso restrito', async () => {
    api.montar('comercial', '/robos/excelsior');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });
});
