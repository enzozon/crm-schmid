import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NomeRobo } from './api';
import { ApiDeTeste, cartao, itemFila, json, rodada } from './apiDeTeste';
import { fraseRodada, quando } from './robosUtils';

let api: ApiDeTeste;

const linha = (nome: string) => screen.findByRole('row', { name: new RegExp(`^${nome}\\b`) });
const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const mudar = (robo: NomeRobo, extra: Parameters<typeof cartao>[1]) => {
  api.cartoes = api.cartoes.map((c) => (c.robo === robo ? { ...c, ...extra } : c));
};
async function abrirPainel() {
  const gatilho = await screen.findByRole('button', { name: 'Disparar todos' });
  gatilho.focus();
  fireEvent.click(gatilho);
  return { gatilho, painel: await screen.findByRole('dialog', { name: 'Disparar robôs' }) };
}
function abrirRecolhido(titulo: string) {
  const bloco = screen.getByRole('heading', { name: titulo }).closest('details');
  if (!bloco) throw new Error('bloco recolhido não encontrado');
  expect(bloco.open).toBe(false);
  bloco.open = true;
  fireEvent(bloco, new Event('toggle'));
  return bloco;
}

beforeEach(() => {
  api = new ApiDeTeste();
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
  window.history.replaceState(null, '', '/');
});

describe('Robôs (/robos)', () => {
  it('mostra o carregando e depois as duas tabelas com estado em palavra, tempos e link', async () => {
    api.rodadas.excelsior = [rodada({ id: 'b' }), rodada({ id: 'a', resultado: 'erro' })];
    mudar('mapfre', { estado: 'sem_dados', ultima_execucao: null, proxima_execucao: null, dias_sem_falha: null });
    api.montar('gestor');
    expect(await screen.findByRole('status', { name: 'Carregando robôs' })).toBeInTheDocument();

    const cadastro = await screen.findByRole('region', { name: 'Cadastro nas seguradoras' });
    expect(within(cadastro).getAllByRole('row')).toHaveLength(5);
    expect(within(screen.getByRole('region', { name: 'Rotinas' })).getAllByRole('row')).toHaveLength(4);

    const excelsior = await linha('Excelsior');
    expect(within(excelsior).getByText('Em dia')).toBeInTheDocument();
    expect(within(excelsior).getByText('A última deu certo')).toBeInTheDocument();
    expect(within(excelsior).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringContaining('Falhou'),
      expect.stringContaining('Concluída'),
    ]);
    expect(within(excelsior).getByRole('link', { name: 'Excelsior' })).toHaveAttribute('href', '/robos/excelsior');

    const mapfre = await linha('MAPFRE');
    for (const texto of ['Sem dados', 'Ainda não rodou', 'Sem horário marcado', 'Sem histórico']) {
      expect(within(mapfre).getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getByText(/Nenhum robô com problema: 6 em dia e 1 ainda sem dados/)).toBeInTheDocument();
  });

  it('erro da API mostra aviso e "Tentar de novo" recupera a tela', async () => {
    api.falhas['/robos'] = 500;
    api.montar('gestor');
    expect(await screen.findByText(/Não foi possível carregar os robôs/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Disparar todos' })).toBeNull();
    delete api.falhas['/robos'];
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await linha('Excelsior')).toBeInTheDocument();
  });

  it('a falha de um bloco não derruba os outros', async () => {
    api.falhas = { '/robos/semana': 500, '/suhai/rodadas': 500, '/mapfre/fila': 500 };
    api.montar('gestor');
    expect(within(await linha('Suhai')).getByText('Não foi possível carregar')).toBeInTheDocument();
    expect(await screen.findByText(/Não foi possível carregar a meta da semana/)).toBeInTheDocument();
    expect(within(await linha('MAPFRE')).getByText('Em dia')).toBeInTheDocument();
  });

  it('sem nenhum robô, cada tabela mostra o vazio', async () => {
    api.cartoes = [];
    api.montar('gestor');
    expect(await screen.findAllByText('Nenhum robô neste grupo.')).toHaveLength(2);
  });

  it('meta da semana: preparados de (preparados + esperando), ou nenhum pedido', async () => {
    api.semana = { ...api.semana, preparados: 8, esperando: 4 };
    api.montar('gestor');
    const ritmo = await screen.findByRole('region', { name: 'Meta da semana e sequência sem falha' });
    await waitFor(() => expect(ritmo).toHaveTextContent('8 de 12 pedidos'));
    expect(within(ritmo).getByText('4 ainda esperam')).toBeInTheDocument();
    expect(within(within(ritmo).getByRole('list', { name: 'Pedidos preparados por dia' })).getAllByRole('listitem')).toHaveLength(5);
  });

  it('semana sem pedido diz "Nenhum pedido nesta semana"', async () => {
    api.montar('gestor');
    expect(await screen.findByText('Nenhum pedido nesta semana')).toBeInTheDocument();
  });

  it('sequência: do maior para o menor, com falha e sem histórico em palavras', async () => {
    mudar('suhai', { dias_sem_falha: 12 });
    mudar('canario', { dias_sem_falha: 0 });
    mudar('backup', { dias_sem_falha: null });
    api.montar('gestor');
    const ritmo = await screen.findByRole('region', { name: 'Meta da semana e sequência sem falha' });
    const itens = within(ritmo).getAllByRole('listitem').map((li) => li.textContent);
    expect(itens[0]).toBe('Suhai12 dias');
    expect(itens.slice(-2)).toEqual(['Teste diárioFalhou há pouco', 'Cópia de segurançaSem histórico']);
    expect(within(ritmo).getByText('5 de 7 mantendo a sequência')).toBeInTheDocument();
  });

  it('robô com problema vem primeiro na frase do topo, com botão para a página dele', async () => {
    mudar('excelsior', {
      estado: 'com_erro',
      ultimo_erro: { codigo: 'banco_nao_encontrado', em: new Date().toISOString() },
      esperando: 1,
    });
    api.montar('gestor');
    const faixa = await screen.findByRole('region', { name: 'Situação geral dos robôs' });
    expect(faixa).toHaveTextContent('Excelsior precisa de você. 6 robôs estão em dia. Há 1 pedido esperando disparo.');
    await waitFor(() => expect(faixa).toHaveTextContent('Ajuste o banco do pedido.'));
    expect(within(faixa).getByRole('link', { name: 'Resolver Excelsior' })).toHaveAttribute('href', '/robos/excelsior');
    expect(within(await linha('Excelsior')).getByText('Precisa de você')).toBeInTheDocument();
  });

  it('tudo em dia: diz que não há nada a fazer', async () => {
    api.montar('gestor');
    const faixa = await screen.findByRole('region', { name: 'Situação geral dos robôs' });
    expect(faixa).toHaveTextContent('Tudo em dia com os 7 robôs. Nenhum pedido esperando.');
  });

  it('administrativo dispara seguradora, mas não rotina, e nem consulta os seletores', async () => {
    for (const r of ['bradesco', 'canario'] as const) mudar(r, { acionavel: false });
    api.montar('administrativo');
    expect(await screen.findByRole('button', { name: 'Disparar Excelsior' })).toBeEnabled();
    const rotina = screen.getByRole('button', { name: 'Disparar Teste diário' });
    expect(rotina).toBeDisabled();
    expect(rotina).toHaveAccessibleDescription('Só o gestor dispara as rotinas');
    expect(screen.getByRole('button', { name: 'Disparar Cópia de segurança' })).toHaveAccessibleDescription(
      'Só roda de madrugada, fora do expediente',
    );
    expect(api.total('/robos/seletores-propostos')).toBe(0);
  });

  it('comercial vê acesso restrito e nenhuma chamada aos robôs', async () => {
    api.montar('comercial');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
    expect(screen.queryByRole('link', { name: 'Robôs' })).toBeNull();
  });

  it('dispara pela linha uma vez só, mesmo com clique duplo, e passa para "Na fila"', async () => {
    api.disparar = () => {
      api.filas.suhai = [itemFila({ situacao: 'na_fila' })];
      return json({ disparados: 1, ignorados: [] }, 202);
    };
    api.montar('gestor');
    const botao = await screen.findByRole('button', { name: 'Disparar Suhai' });
    act(() => {
      botao.click();
      botao.click();
    });
    expect(await within(await linha('Suhai')).findByText('Na fila')).toBeInTheDocument();
    await waitFor(() => expect(api.disparos()).toEqual(['suhai']));
    expect(botao).toBeDisabled();
    expect(botao).toHaveAccessibleDescription('Já está na fila');
  });

  it.each([
    [403, 'Seu perfil não pode disparar este robô.'],
    [409, 'Já está em andamento ou não pode rodar agora.'],
    [423, 'Este robô está desligado na configuração.'],
    [500, 'Não foi possível disparar. Tente de novo.'],
  ])('recusa %i aparece na linha do robô', async (status, texto) => {
    api.disparar = () => new Response(null, { status });
    api.montar('gestor');
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar Suhai' }));
    expect(await within(await linha('Suhai')).findByRole('alert')).toHaveTextContent(texto);
  });

  it('pedido recusado explica o motivo; "ja_na_fila" não vira problema', async () => {
    api.disparar = (robo) =>
      json({ disparados: 0, ignorados: [{ par_id: 'p', motivo: robo === 'suhai' ? 'sem_aceite' : 'ja_na_fila' }] }, 202);
    api.montar('gestor');
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar Suhai' }));
    expect(
      await within(await linha('Suhai')).findByText('1 pedido ficou de fora: falta o corretor aceitar o termo da seguradora.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Disparar MAPFRE' }));
    expect(await within(await linha('MAPFRE')).findByText('Pronto')).toBeInTheDocument();
  });

  it('atualiza a cada 30 s; com disparo em andamento, a cada 5 s, até ficar pronto', async () => {
    vi.useFakeTimers();
    api.montar('gestor');
    await avancar(50);
    expect(api.total('/robos')).toBe(1);
    await avancar(29_000);
    expect(api.total('/robos')).toBe(1);
    await avancar(1_000);
    expect(api.total('/robos')).toBe(2);

    api.filas.suhai = [itemFila({ situacao: 'rodando' })];
    fireEvent.click(screen.getByRole('button', { name: 'Disparar Suhai' }));
    await avancar(50);
    const suhai = screen.getByRole('row', { name: /^Suhai\b/ });
    expect(within(suhai).getByText('Rodando')).toBeInTheDocument();
    const antes = api.total('/robos');
    await avancar(5_000);
    expect(api.total('/robos')).toBe(antes + 1);

    api.filas.suhai = [itemFila({ situacao: 'previa_pronta' })];
    await avancar(5_000);
    expect(within(suhai).getByText('Pronto')).toBeInTheDocument();
  });

  it('rotina: rodada nova com falha depois do disparo vira "Precisa de você"', async () => {
    api.rodadas.canario = [rodada({ id: 'velha', resultado: 'erro' })];
    api.disparar = () => {
      api.rodadas.canario = [rodada({ id: 'nova', resultado: 'parcial' }), ...(api.rodadas.canario ?? [])];
      return json({ disparados: 1, ignorados: [] }, 202);
    };
    api.montar('gestor');
    const canario = await linha('Teste diário');
    expect(within(canario).getByText('Em dia')).toBeInTheDocument();
    fireEvent.click(within(canario).getByRole('button'));
    expect(await within(canario).findByText('A rodada do disparo terminou com problema.')).toBeInTheDocument();
  });

  it('falha do lote que já saiu das 3 últimas rodadas não vira "Pronto"', async () => {
    api.disparar = () => {
      api.rodadas.suhai = ['r-5', 'r-4', 'r-3'].map((id) => rodada({ id }));
      api.filas.suhai = [
        itemFila({ par_id: 'p1', preparo_situacao: 'ja_cadastrado', preparo_motivo: 'banco_nao_encontrado' }),
        itemFila({ par_id: 'p2', preparo_situacao: 'revisao_manual', preparo_motivo: 'banco_nao_encontrado' }),
        itemFila({ par_id: 'p3', situacao: 'previa_pronta', preparo_situacao: 'previa_pronta' }),
      ];
      return json({ disparados: 5, ignorados: [{ par_id: 'p4', motivo: 'envio_sem_reconciliacao' }] }, 202);
    };
    api.montar('gestor');
    const suhai = await linha('Suhai');
    fireEvent.click(within(suhai).getByRole('button'));
    expect(await within(suhai).findByText('Precisa de você')).toBeInTheDocument();
    expect(within(suhai).queryByText('Pronto')).toBeNull();
    await waitFor(() =>
      expect(suhai).toHaveTextContent(
        '1 pedido ficou de fora: há um envio sem confirmação; confira no site da seguradora e reconcilie no pedido. ' +
          '2 pedidos não foram preparados: Banco fora da lista do site.',
      ),
    );
  });

  it('prévia que só ficou velha depois do disparo continua "Pronto"', async () => {
    api.disparar = () => {
      api.filas.suhai = [itemFila({ preparo_situacao: 'previa_pronta' }), itemFila({ par_id: 'novo' })];
      return json({ disparados: 1, ignorados: [] }, 202);
    };
    api.montar('gestor');
    const suhai = await linha('Suhai');
    fireEvent.click(within(suhai).getByRole('button'));
    expect(await within(suhai).findByText('Pronto')).toBeInTheDocument();
  });

  describe('painel "Disparar robôs"', () => {
    beforeEach(() => {
      mudar('excelsior', { esperando: 2 });
      mudar('suhai', { esperando: 1 });
      mudar('mapfre', { esperando: 3, bloqueio: 'Falta configurar o acesso' });
    });

    it('marca quem tem pedido, deixa o resto desmarcado e o bloqueado com motivo', async () => {
      api.montar('gestor');
      const { painel } = await abrirPainel();
      const caixa = (nome: RegExp) => within(painel).getByRole('checkbox', { name: nome });
      expect(caixa(/^Excelsior/)).toBeChecked();
      expect(caixa(/^Bradesco/)).not.toBeChecked();
      expect(caixa(/^Bradesco/)).toBeEnabled();
      expect(caixa(/^MAPFRE.*Falta configurar o acesso/)).toBeDisabled();
      expect(caixa(/^Cópia de segurança.*Só roda de madrugada/)).toBeDisabled();
      expect(painel).toHaveTextContent('O disparo só prepara a prévia.');
      expect(within(painel).getByRole('status')).toHaveTextContent('4 robôs marcados · 3 pedidos esperando');
      for (const nome of [/^Excelsior/, /^Suhai/, /^Coleta Bradesco/, /^Teste diário/]) fireEvent.click(caixa(nome));
      expect(within(painel).getByRole('button', { name: 'Confirmar disparo' })).toBeDisabled();
      expect(within(painel).getByRole('status')).toHaveTextContent('Marque pelo menos 1 robô');
    });

    // prender o foco é do <dialog> nativo, que o jsdom não simula
    it('teclado: ao confirmar o foco segue para o botão final; Esc fecha e devolve a quem abriu', async () => {
      api.montar('gestor');
      const { gatilho, painel } = await abrirPainel();
      const confirmar = within(painel).getByRole('button', { name: 'Confirmar disparo' });
      confirmar.focus();
      fireEvent.click(confirmar);
      await waitFor(() =>
        expect(within(painel).getByRole('button', { name: /Fechar e acompanhar|Concluir/ })).toHaveFocus(),
      );
      // Esc no <dialog> nativo dispara "cancel"
      fireEvent(painel, new Event('cancel', { cancelable: true }));
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      expect(gatilho).toHaveFocus();
    });

    it('falha no meio do lote fica na linha dela e os outros seguem, em sequência', async () => {
      let emVoo = 0;
      let maximo = 0;
      api.disparar = async (robo) => {
        maximo = Math.max(maximo, ++emVoo);
        await new Promise((r) => setTimeout(r, 5));
        emVoo--;
        return robo === 'suhai' ? new Response(null, { status: 500 }) : json({ disparados: 1, ignorados: [] }, 202);
      };
      api.montar('gestor');
      const { painel } = await abrirPainel();
      fireEvent.click(within(painel).getByRole('button', { name: 'Confirmar disparo' }));
      await waitFor(() => expect(within(painel).getByRole('button', { name: 'Concluir' })).toBeInTheDocument());
      expect(api.disparos()).toEqual(['excelsior', 'suhai', 'bradesco', 'canario']);
      expect(maximo).toBe(1);

      const item = (nome: string) =>
        within(painel).getAllByRole('listitem').find((li) => li.textContent.startsWith(nome)) as HTMLElement;
      expect(item('Suhai')).toHaveTextContent('Não foi possível disparar. Tente de novo.');
      expect(item('Suhai')).toHaveTextContent('Precisa de você');
      expect(item('Excelsior')).toHaveTextContent('Pronto');
      expect(item('Teste diário')).toHaveTextContent('Pronto');
      expect(item('MAPFRE')).toHaveTextContent('Não incluído');
      expect(within(painel).getByRole('status')).toHaveTextContent('3 prontos · 1 precisa de você');
      expect(within(painel).getByRole('link', { name: 'Ver Suhai' })).toHaveAttribute('href', '/robos/suhai');
    });

    it('fechar no meio não interrompe, e o botão do topo reabre o andamento', async () => {
      let soltar = () => {};
      api.disparar = (robo) =>
        robo === 'excelsior'
          ? new Promise((r) => {
              soltar = () => r(json({ disparados: 1, ignorados: [] }, 202));
            })
          : json({ disparados: 1, ignorados: [] }, 202);
      api.montar('gestor');
      const { painel } = await abrirPainel();
      fireEvent.click(within(painel).getByRole('button', { name: 'Confirmar disparo' }));
      fireEvent.click(await within(painel).findByRole('button', { name: 'Fechar e acompanhar na lista' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Ver andamento do disparo' }));
      expect(within(await screen.findByRole('dialog')).queryByRole('checkbox')).toBeNull();
      soltar();
      await waitFor(() => expect(api.disparos()).toHaveLength(4));
    });

    it('sessão expirada no meio do lote para e leva ao login', async () => {
      api.disparar = () => new Response(null, { status: 401 });
      api.montar('gestor');
      const { painel } = await abrirPainel();
      fireEvent.click(within(painel).getByRole('button', { name: 'Confirmar disparo' }));
      await waitFor(() => expect(window.location.pathname).toBe('/entrar'));
      expect(api.disparos()).toEqual(['excelsior']);
    });
  });

  describe('erros e seletores, recolhidos', () => {
    it('a lista de erros só é buscada ao abrir e leva ao detalhe com a leitura da IA', async () => {
      api.diagnostico = {
        causa: 'layout_mudou',
        explicacao_pt: 'O botão Próximo mudou de id.',
        seletor_sugerido: '#btnAvancar',
        confianca: 0.85,
      };
      api.montar('administrativo');
      await linha('Excelsior');
      expect(api.chamadas.some((c) => c.includes('/robos/erros'))).toBe(false);
      const bloco = abrirRecolhido('Erros recentes');
      fireEvent.click(await within(bloco).findByRole('button', { name: /Banco fora da lista do site/ }));
      const dialogo = await screen.findByRole('dialog');
      expect(await within(dialogo).findByText('Ajuste o banco do pedido.')).toBeInTheDocument();
      expect(within(dialogo).getByRole('heading', { name: 'O que a IA viu' })).toBeInTheDocument();
      expect(within(dialogo).getByText('#btnAvancar')).toBeInTheDocument();
    });

    it('mostra o vazio e o erro da lista', async () => {
      api.erros = [];
      api.montar('gestor');
      await linha('Excelsior');
      const bloco = abrirRecolhido('Erros recentes');
      fireEvent.change(within(bloco).getByLabelText('Período'), { target: { value: '30' } });
      expect(await within(bloco).findByText('Nenhum erro nos últimos 30 dias.')).toBeInTheDocument();
      vi.mocked(globalThis.fetch).mockImplementation(async () => new Response(null, { status: 500 }));
      fireEvent.change(within(bloco).getByLabelText('Tipo'), { target: { value: 'bloqueio' } });
      expect(await within(bloco).findByText(/Não foi possível carregar os erros/)).toBeInTheDocument();
    });

    it('gestor abre os seletores propostos', async () => {
      api.montar('gestor');
      await screen.findByRole('heading', { name: 'Seletores propostos pela IA' });
      const bloco = abrirRecolhido('Seletores propostos pela IA');
      expect(await within(bloco).findByText('#btnAvancar')).toBeInTheDocument();
      expect(within(bloco).getByText(/nunca aplica sozinho/)).toBeInTheDocument();
    });
  });
});

describe('textos', () => {
  it('quando() usa o dia de São Paulo', () => {
    const agora = new Date('2026-12-15T01:30:00Z'); // ainda dia 14 às 22:30
    expect(quando('2026-12-14T14:06:00Z', agora)).toBe('Hoje, 11:06');
    expect(quando('2026-12-14T02:00:00Z', agora)).toBe('Ontem, 23:00');
    expect(quando('2026-12-15T10:30:00Z', agora)).toBe('Amanhã, 07:30');
    expect(quando('2026-12-10T09:00:00Z', agora)).toBe('10/12, 06:00');
  });

  it.each([
    ['prévia: 1 par, previa_pronta', 'ok', 'Preparou a prévia de 1 pedido.'],
    ['envio: 1 par, erro', 'erro', 'Não concluiu o envio de 1 pedido aprovado.'],
    ['coleta ok: 3 arquivo(s) baixado(s)', 'ok', 'Buscou os relatórios: 3 arquivos baixados.'],
    ['canário: 4 de 4 ok', 'ok', 'O site abriu e continua igual.'],
    ['backup diário: ok', 'ok', 'Guardou a cópia do dia.'],
    ['texto novo do robô', 'ok', 'texto novo do robô'],
  ] as const)('traduz "%s"', (resumo, resultado, frase) => {
    expect(fraseRodada({ resumo, resultado })).toBe(frase);
  });
});
