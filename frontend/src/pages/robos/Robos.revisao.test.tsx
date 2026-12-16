import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Cartao, NomeRobo } from './api';
import { ApiDeTeste, erroRobo, itemFila, json } from './apiDeTeste';
import { mensagemFalhaDisparo } from './disparo';
import { motivoFila, orientacaoDoCodigo, resolverMotivo } from './robosUtils';

// Correções da revisão da spec 035 (tarefa 349f). Apenas dados fictícios.
let api: ApiDeTeste;

const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

function mudar(robo: NomeRobo, extra: Partial<Cartao>) {
  api.cartoes = api.cartoes.map((c) =>
    (c as Cartao).robo === robo ? { ...(c as Cartao), ...extra } : c,
  );
}

async function encontrarCartao(nome: string): Promise<HTMLElement> {
  const titulo = await screen.findByRole('heading', { name: nome, level: 3 });
  return titulo.closest('article')!;
}

const cartaoAgora = (nome: string) =>
  screen.getByRole('heading', { name: nome, level: 3 }).closest('article')!;

const pedido = (n: number) =>
  itemFila({
    par_id: `par-${n}`,
    pedido_id: `ped-${n}`,
    protocolo: `CAD-${String(n).padStart(4, '0')}`,
    corretora: `Corretora ${n}`,
  });

beforeEach(() => {
  api = new ApiDeTeste();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, '', '/');
});

describe('Disparo (revisão)', () => {
  it('clique duplo no Disparar de uma rotina dispara uma vez só', async () => {
    let liberar: (r: Response) => void = () => undefined;
    api.disparar = () => new Promise<Response>((resolve) => (liberar = resolve));
    api.montar('gestor', '/robos/canario');
    const botao = await screen.findByRole('button', { name: 'Disparar' });
    fireEvent.click(botao);
    fireEvent.click(botao);
    await act(async () => liberar(json({ disparados: 1, ignorados: [] }, 202)));
    expect(api.disparos()).toHaveLength(1);
  });

  it('409 robo_pausado mostra só a mensagem e não muda o selo para Falhou', async () => {
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 } });
    api.filas.suhai = [pedido(1)];
    api.disparar = () => json({ detail: 'robo_pausado' }, 409);
    api.montar('gestor');
    const card = await encontrarCartao('Suhai');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Suhai' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Suhai' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    expect(await within(janela).findAllByText('Este robô está com o disparo pausado.')).not.toHaveLength(0);
    fireEvent.click(within(janela).getByRole('button', { name: 'Fechar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(within(card).queryByText('Falhou')).toBeNull();
    expect(within(card).getByText('Este robô está com o disparo pausado.')).toBeInTheDocument();
  });

  it('com todos os prontos na fila, o motivo do botão diz isso; 2º clique de um duplo no fundo não fecha a janela', async () => {
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 } });
    api.filas.suhai = [pedido(1)];
    api.montar('gestor');
    const card = await encontrarCartao('Suhai');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Suhai' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Suhai' });
    api.filas.suhai = [{ ...pedido(1), situacao: 'na_fila' }];
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    const fechar = await within(janela).findByRole('button', { name: 'Fechar' });
    await waitFor(() => expect(fechar).toBeEnabled());
    fireEvent.click(janela, { detail: 2 });
    expect(screen.getByRole('dialog', { name: 'Disparar Suhai' })).toBeInTheDocument();
    fireEvent.click(janela, { detail: 1 });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(await within(card).findByText('Os pedidos prontos já estão na fila do robô.')).toBeInTheDocument();
  });

  it('erro de rede também só mostra a mensagem', () => {
    expect(mensagemFalhaDisparo(new TypeError('rede'))).toBe('Não foi possível disparar. Tente de novo.');
  });

  it('com mais de 100 pedidos marca 100 e trava o resto; desmarcar libera uma vaga', async () => {
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 120, previa: 0, esperando: 0 } });
    api.filas.suhai = Array.from({ length: 120 }, (_, i) => pedido(i + 1));
    api.montar('gestor');
    const card = await encontrarCartao('Suhai');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Suhai' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Suhai' });
    const caixas = within(janela).getAllByRole('checkbox');
    expect(caixas).toHaveLength(120);
    expect(caixas.filter((c) => (c as HTMLInputElement).checked)).toHaveLength(100);
    expect(caixas[100]).toBeDisabled();
    expect(within(janela).getByRole('button', { name: 'Confirmar disparo (100)' })).toBeEnabled();
    fireEvent.click(caixas[0]!);
    expect(caixas[100]).toBeEnabled();
    fireEvent.click(caixas[100]!);
    expect(caixas[101]).toBeDisabled();
  });

  it('pedido que sai da fila conta como "Saiu da fila" e a atualização preserva a caixa desmarcada', async () => {
    vi.useFakeTimers();
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 3, previa: 0, esperando: 0 } });
    api.filas.suhai = [pedido(1), pedido(2), pedido(3)];
    api.montar('gestor');
    await avancar(50);
    const card = cartaoAgora('Suhai');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Suhai' }));
    await avancar(20);
    const janela = screen.getByRole('dialog', { name: 'Disparar Suhai' });
    fireEvent.click(within(janela).getByRole('checkbox', { name: /Corretora 2/ }));

    // chega a atualização; entra um pedido novo e a caixa desmarcada continua assim
    api.filas.suhai = [pedido(1), pedido(2), pedido(3), pedido(4)];
    await avancar(30_000);
    expect(within(janela).getAllByRole('checkbox')).toHaveLength(4);
    expect(within(janela).getByRole('checkbox', { name: /Corretora 2/ })).not.toBeChecked();
    expect(within(janela).getByRole('checkbox', { name: /Corretora 1/ })).toBeChecked();
    expect(within(janela).getByRole('checkbox', { name: /Corretora 4/ })).not.toBeChecked();

    // dispara 1 e 3; o 1 some da fila e o 3 segue na fila
    api.disparar = () => {
      api.filas.suhai = [pedido(2), itemFila({ ...pedido(3), situacao: 'na_fila' })];
      return json({ disparados: 2, ignorados: [] }, 202);
    };
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (2)' }));
    await avancar(50);
    await avancar(5_000);
    expect(within(janela).getByText('Saiu da fila')).toBeInTheDocument();
  });

  it('depois de uma falha de carga, a primeira fila válida chega com tudo marcado', async () => {
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 2, previa: 0, esperando: 0 } });
    api.filas.suhai = [pedido(1), pedido(2)];
    api.falhas['/robos/suhai/fila'] = 500;
    vi.useFakeTimers();
    api.montar('gestor');
    await avancar(50);
    const card = cartaoAgora('Suhai');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Suhai' }));
    await avancar(20);
    const janela = screen.getByRole('dialog', { name: 'Disparar Suhai' });
    expect(within(janela).queryAllByRole('checkbox')).toHaveLength(0);
    delete api.falhas['/robos/suhai/fila'];
    await avancar(30_000);
    expect(within(janela).getAllByRole('checkbox').every((c) => (c as HTMLInputElement).checked)).toBe(true);
    expect(within(janela).getAllByRole('checkbox')).toHaveLength(2);
  });

  it('cartão: só desliga com pausa ou sem pedido pronto esperando', async () => {
    mudar('suhai', { etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 } });
    // um pedido rodando e outro esperando: continua dando para disparar
    api.filas.suhai = [itemFila({ par_id: 'a', situacao: 'rodando' }), pedido(2)];
    api.montar('gestor');
    const card = await encontrarCartao('Suhai');
    expect(within(card).getByRole('button', { name: 'Disparar Suhai' })).toBeEnabled();
  });
});

describe('Lista de pedidos (revisão)', () => {
  async function abrirFaltaDado() {
    mudar('excelsior', { etapas: { falta_dado: 1, pronto: 0, previa: 0, esperando: 0 } });
    api.filas.excelsior = [
      itemFila({ par_id: 'fd', pedido_id: 'ped-fd', etapa: 'falta_dado', faltas: ['aceite'] }),
    ];
    api.montar('gestor');
    const card = await encontrarCartao('Excelsior');
    fireEvent.click(within(card).getByRole('button', { name: /1\s*Falta dado ou documento/ }));
    return screen.findByRole('dialog', { name: /Excelsior · Falta dado/ });
  }

  it('404 da pausa explica que falta configuração', async () => {
    api.falhas['/robos/excelsior/pausa'] = 404;
    api.montar('gestor', '/robos/excelsior');
    fireEvent.click(await screen.findByRole('button', { name: 'Pausar disparo' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Pausar disparo de Excelsior' });
    fireEvent.change(within(dialogo).getByLabelText(/Motivo da pausa/i), {
      target: { value: 'Manutenção do portal.' },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar pausa' }));
    expect(await within(dialogo).findByText(/ainda não tem configuração/)).toBeInTheDocument();
  });

  it.each([
    [422, /não tem cadastro aberto/],
    [503, /portal do corretor ainda não está configurado/],
  ])('link com status %s mostra mensagem própria', async (status, texto) => {
    api.gerarLink = () => json({ detail: 'x' }, status);
    const gaveta = await abrirFaltaDado();
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Gerar link de completar' }));
    fireEvent.click(await within(gaveta).findByRole('button', { name: 'Confirmar e gerar link' }));
    expect(await within(gaveta).findByText(texto)).toBeInTheDocument();
  });

  it('ao pedir o link, o foco vai para a confirmação', async () => {
    const gaveta = await abrirFaltaDado();
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Gerar link de completar' }));
    const aviso = await within(gaveta).findByText(/deixar de valer/);
    await waitFor(() => expect(document.activeElement).toBe(aviso.closest('[role="alert"]')));
  });

  it('abas têm tabpanel e respondem a setas, Home e End', async () => {
    const gaveta = await abrirFaltaDado();
    const abas = within(gaveta).getAllByRole('tab');
    expect(abas[0]).toHaveAttribute('aria-selected', 'true');
    expect(abas[0]).toHaveAttribute('tabindex', '0');
    expect(abas[1]).toHaveAttribute('tabindex', '-1');
    const painel = within(gaveta).getByRole('tabpanel');
    expect(painel).toHaveAttribute('aria-labelledby', abas[0]!.id);
    fireEvent.keyDown(abas[0]!, { key: 'ArrowRight' });
    expect(abas[1]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(abas[1]);
    fireEvent.keyDown(abas[1]!, { key: 'End' });
    expect(abas[3]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[3]!, { key: 'ArrowRight' });
    expect(abas[0]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[0]!, { key: 'ArrowLeft' });
    expect(abas[3]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(abas[3]!, { key: 'Home' });
    expect(abas[0]).toHaveAttribute('aria-selected', 'true');
  });

  it('textos novos: envio indeterminado, envio aprovado em andamento e atualizado em', async () => {
    mudar('excelsior', { etapas: { falta_dado: 0, pronto: 2, previa: 1, esperando: 1 } });
    api.filas.excelsior = [
      itemFila({ par_id: 'a', etapa: 'pronto', situacao: 'na_fila', preparo_situacao: 'previa_pronta' }),
      itemFila({ par_id: 'b', etapa: 'pronto', situacao: 'rodando', preparo_situacao: 'previa_pronta' }),
      itemFila({ par_id: 'c', etapa: 'previa' }),
      itemFila({ par_id: 'd', etapa: 'esperando', situacao: null, motivo: 'envio_indeterminado' }),
    ];
    api.montar('gestor');
    const card = await encontrarCartao('Excelsior');
    fireEvent.click(within(card).getByRole('button', { name: /2\s*Pronto para disparar/ }));
    const gaveta = await screen.findByRole('dialog', { name: /Excelsior · Pronto/ });
    expect(within(gaveta).getAllByText('Envio aprovado em andamento')).toHaveLength(2);
    fireEvent.click(within(gaveta).getByRole('tab', { name: /Prévia para aprovar/ }));
    expect(within(gaveta).getByText(/Atualizado em/)).toBeInTheDocument();
    expect(within(gaveta).queryByText(/Prévia pronta desde/)).toBeNull();
    fireEvent.click(within(gaveta).getByRole('tab', { name: /Esperando a seguradora/ }));
    expect(
      within(gaveta).getByText('O robô clicou em enviar, mas não confirmou. Confira no site da seguradora.'),
    ).toBeInTheDocument();
  });

  it('"Ver prévias para aprovar" do painel sempre abre na aba Prévia', async () => {
    mudar('excelsior', { etapas: { falta_dado: 0, pronto: 1, previa: 1, esperando: 0 } });
    api.filas.excelsior = [pedido(1), itemFila({ par_id: 'pv', etapa: 'previa', corretora: 'Corretora Prévia' })];
    api.disparar = () => json({ disparados: 1, ignorados: [] }, 202);
    api.montar('gestor');
    const card = await encontrarCartao('Excelsior');
    fireEvent.click(within(card).getByRole('button', { name: /1\s*Prévia para aprovar/ }));
    let gaveta = await screen.findByRole('dialog', { name: /Excelsior · Prévia/ });
    fireEvent.click(within(gaveta).getByRole('tab', { name: /Pronto para disparar/ }));
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Disparar Excelsior' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    fireEvent.click(await within(janela).findByRole('button', { name: 'Ver prévias para aprovar' }));
    gaveta = await screen.findByRole('dialog', { name: /Excelsior · Prévia/ });
    expect(within(gaveta).getByRole('tab', { name: /Prévia para aprovar/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });
});

describe('Falhas de 30 dias (revisão)', () => {
  const tres = [
    erroRobo({ id: 'e1', resolvida: false }),
    erroRobo({ id: 'e2', resolvida: false }),
    erroRobo({ id: 'e3', resolvida: true }),
  ];

  it('mantém "Carregar mais" com filtro vazio, usa "+" no contador e mantém a lista se a segunda página falha', async () => {
    api.erros = tres;
    api.tamanhoPaginaErros = 2;
    api.montar('gestor', '/robos/excelsior');
    const secao = await screen.findByRole('region', { name: 'Falhas de 30 dias' });
    expect(await within(secao).findByRole('button', { name: 'Todas (2+)' })).toBeInTheDocument();
    fireEvent.click(within(secao).getByRole('button', { name: 'Resolvidas (0+)' }));
    expect(within(secao).getByText(/Nenhuma falha neste filtro/)).toBeInTheDocument();

    api.falharPaginaErros = true;
    fireEvent.click(within(secao).getByRole('button', { name: 'Carregar mais falhas' }));
    expect(await within(secao).findByText(/Não foi possível carregar mais falhas/)).toBeInTheDocument();
    fireEvent.click(within(secao).getByRole('button', { name: 'Todas (2+)' }));
    expect(within(secao).getAllByRole('article')).toHaveLength(2);

    api.falharPaginaErros = false;
    fireEvent.click(within(secao).getByRole('button', { name: 'Carregar mais falhas' }));
    expect(await within(secao).findByRole('button', { name: 'Todas (3)' })).toBeInTheDocument();
    expect(within(secao).queryByRole('button', { name: 'Carregar mais falhas' })).toBeNull();
    expect(within(secao).queryByText(/Não foi possível carregar mais/)).toBeNull();
  });

  it('a atualização recarrega a primeira página sem esqueleto e sem perder páginas carregadas', async () => {
    vi.useFakeTimers();
    api.erros = tres;
    api.tamanhoPaginaErros = 2;
    api.montar('gestor', '/robos/excelsior');
    await avancar(100);
    const secao = screen.getByRole('region', { name: 'Falhas de 30 dias' });
    fireEvent.click(within(secao).getByRole('button', { name: 'Carregar mais falhas' }));
    await avancar(50);
    expect(within(secao).getByRole('button', { name: 'Todas (3)' })).toBeInTheDocument();

    api.erros = [erroRobo({ id: 'e0', resolvida: false }), ...tres];
    await avancar(30_000);
    expect(within(secao).queryByRole('status', { name: /Carregando falhas/ })).toBeNull();
    expect(within(secao).getByRole('button', { name: 'Todas (4)' })).toBeInTheDocument();
  });

  it('falha resolvida de rotina diz que a rotina rodou bem depois', async () => {
    api.erros = [erroRobo({ id: 'r1', robo: 'canario', resolvida: true })];
    api.montar('gestor', '/robos/canario');
    expect(await screen.findByText('A rotina rodou bem depois.')).toBeInTheDocument();
  });
});

describe('Leitura que falha depois da primeira carga (revisão)', () => {
  it('mostra "Dados de HH:MM, sem atualização." em /robos e na página do robô', async () => {
    vi.useFakeTimers();
    api.montar('gestor');
    await avancar(50);
    expect(screen.queryByText(/sem atualização/)).toBeNull();
    api.falhas['/robos/suhai/rodadas'] = 500;
    await avancar(30_000);
    expect(screen.getByText(/^Dados de \d{2}:\d{2}, sem atualização\.$/)).toBeInTheDocument();
    delete api.falhas['/robos/suhai/rodadas'];
    await avancar(30_000);
    expect(screen.queryByText(/sem atualização/)).toBeNull();
  });

  it('na página do robô também', async () => {
    vi.useFakeTimers();
    api.montar('gestor', '/robos/excelsior');
    await avancar(50);
    api.falhas['/robos/excelsior/fila'] = 500;
    await avancar(30_000);
    expect(screen.getByText(/^Dados de \d{2}:\d{2}, sem atualização\.$/)).toBeInTheDocument();
  });
});

describe('Detalhes (revisão)', () => {
  it('rotina não mostra selo de versão', async () => {
    api.montar('gestor');
    const card = await encontrarCartao('Teste diário');
    expect(within(card).queryByText(/Versão/)).toBeNull();
  });

  it('administrativo vê "Prints só para o gestor"', async () => {
    api.rodadas.excelsior = [
      {
        id: 'r-1',
        robo: 'excelsior',
        iniciada_em: new Date().toISOString(),
        terminada_em: new Date().toISOString(),
        duracao_s: 10,
        resultado: 'ok',
        resumo: 'prévia: 1 par, previa_pronta',
        motivo: null,
        motivo_info: null,
        detalhe: {},
        prints: 0,
      },
    ];
    api.montar('administrativo', '/robos/excelsior');
    expect(await screen.findByText('Prints só para o gestor')).toBeInTheDocument();
    expect(screen.queryByText('Sem print nesta rodada.')).toBeNull();
  });
});

describe('Textos (revisão)', () => {
  it('ignorado previa_pronta ganha frase própria', () => {
    expect(motivoFila('previa_pronta', 'excelsior', {})).toBe('a prévia já está pronta');
  });

  it('título igual ao código vira texto amigável', () => {
    const base = {
      id: 'r',
      robo: 'excelsior',
      iniciada_em: '',
      terminada_em: '',
      duracao_s: 1,
      resultado: 'erro',
      resumo: '',
      detalhe: {},
      prints: 0,
      motivo: 'codigo_novo',
      motivo_info: { titulo: 'codigo_novo', explicacao: 'x', acao: 'y' },
    } as const;
    expect(resolverMotivo(base, {}, {})?.titulo).toBe('Falha registrada pelo robô');
    const catalogo = {
      codigo_novo: {
        robo: 'excelsior',
        tipo: 'tecnico',
        titulo: 'codigo_novo',
        o_que_aconteceu: 'a',
        como_corrigir: 'b',
      },
    } as const;
    expect(orientacaoDoCodigo('codigo_novo', 'excelsior', catalogo, 'codigo_novo').titulo).toBe(
      'Falha registrada pelo robô',
    );
  });
});
