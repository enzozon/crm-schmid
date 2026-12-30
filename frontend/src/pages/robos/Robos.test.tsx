import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Cartao, NomeRobo } from './api';
import { ApiDeTeste, iso, itemFila, json, rodada } from './apiDeTeste';
import { descreverFaltas, formatarVersaoRobo, fraseRodada, motivoFila, quando } from './robosUtils';

let api: ApiDeTeste;

const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

function mudar(robo: NomeRobo, extra: Partial<Cartao>) {
  api.cartoes = api.cartoes.map((c) =>
    typeof c === 'object' && c !== null && (c as Cartao).robo === robo
      ? { ...(c as Cartao), ...extra }
      : c,
  );
}

async function encontrarCartao(nome: string): Promise<HTMLElement> {
  const titulo = await screen.findByRole('heading', { name: nome, level: 3 });
  const artigo = titulo.closest('article');
  if (!artigo) throw new Error(`Cartão de ${nome} não encontrado`);
  return artigo;
}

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

describe('Tela /robos v4 (spec 035 — tarefa 4)', () => {
  it('mostra carregando, cartões das 5 seguradoras, rotinas menores, versões, 7 dias e última falha sem meta semanal nem sequência', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 4, pronto: 2, previa: 1, esperando: 5 },
      sete_dias: { preparados: 9, enviados: 3, falhas: 2 },
      versao: { codigo: 'bb65b70', data: '2026-12-15', atual: true },
      ultimo_erro: { codigo: 'segunda_etapa_nao_abriu', em: iso(40), resolvida: true },
    });
    mudar('suhai', {
      versao: { codigo: '1122334', data: '2026-12-10', atual: false },
      envio_real: true,
    });
    mudar('mapfre', {
      versao: null,
      envio_real: null,
      ultimo_erro: { codigo: 'banco_nao_encontrado', em: iso(15), resolvida: false },
    });
    mudar('canario', {
      versao: null,
    });
    api.rodadas.excelsior = [rodada({ id: 'r-ok', resultado: 'ok' })];

    api.montar('gestor');
    // findBy já falha se não achar; conferir de novo depois do await corre com a chegada dos dados
    await screen.findByRole('status', { name: 'Carregando robôs' });

    const exc = await encontrarCartao('Excelsior');
    expect(within(exc).getByText('Versão bb65b70, de 15/12')).toBeInTheDocument();
    expect(within(exc).getByText('Envio real desligado')).toBeInTheDocument();
    expect(within(exc).getByText(/9 preparados · 3 enviados · 2 falhas/)).toBeInTheDocument();
    expect(within(exc).getByText(/Última falha:.*\(resolvida\)/)).toBeInTheDocument();
    expect(within(exc).getByText('A segunda etapa do site não abriu após o CNPJ.')).toBeInTheDocument();
    expect(within(exc).getByText('Nada agora. O pedido já avançou depois.')).toBeInTheDocument();
    // Código técnico não aparece na tela
    expect(within(exc).queryByText('segunda_etapa_nao_abriu')).toBeNull();

    const suhai = await encontrarCartao('Suhai');
    expect(within(suhai).getByText('Versão antiga: precisa reiniciar')).toBeInTheDocument();
    expect(within(suhai).getByText('Envio real ativo')).toBeInTheDocument();

    const mapfre = await encontrarCartao('MAPFRE');
    expect(within(mapfre).getByText('Versão não informada')).toBeInTheDocument();
    expect(within(mapfre).getByText('Envio real não informado')).toBeInTheDocument();
    expect(within(mapfre).getByText('Ajuste o banco do pedido.')).toBeInTheDocument();

    const rotina = await encontrarCartao('Teste diário');
    expect(within(rotina).queryByText(/^Versão/)).toBeNull();
    expect(within(rotina).getByRole('link', { name: 'Ver robô Teste diário' })).toHaveAttribute(
      'href',
      '/robos/canario',
    );

    // Meta da semana e sequência sem falha saíram
    expect(screen.queryByText(/Meta da semana/i)).toBeNull();
    expect(screen.queryByText(/Dias seguidos sem falha/i)).toBeNull();
    expect(api.chamadas.some((c) => c.includes('/robos/semana'))).toBe(false);
  });

  it('Precisa de você agora destaca até 3 prioridades com motivo e botão', async () => {
    mudar('bradesco_cadastro', {
      estado: 'com_erro',
      ultimo_erro: { codigo: 'ja_cadastrado', em: iso(10), resolvida: false },
    });
    mudar('excelsior', {
      etapas: { falta_dado: 3, pronto: 0, previa: 2, esperando: 0 },
    });
    mudar('suhai', {
      versao: { codigo: '0099887', data: '2026-12-01', atual: false },
    });
    mudar('mapfre', {
      pausado_motivo: 'Seguradora fechou novos cadastros.',
    });
    api.filas.excelsior = [
      itemFila({ par_id: 'pv-1', pedido_id: 'ped-pv1', protocolo: 'EX-0099', etapa: 'previa' }),
    ];

    api.montar('gestor');
    const secao = await screen.findByRole('region', { name: 'Precisa de você agora' });
    const prioridades = within(secao).getAllByRole('heading', { level: 3 });
    expect(prioridades.map((titulo) => titulo.textContent)).toEqual([
      'Bradesco falhou na última rodada',
      '2 prévias para aprovar',
      'Suhai precisa reiniciar',
    ]);

    fireEvent.click(within(secao).getByRole('link', { name: 'Ver prévias para aprovar' }));
    const coluna = await screen.findByRole('region', { name: 'Prévia para aprovar' });
    expect(await within(coluna).findByText('EX-0099')).toBeInTheDocument();
    expect(window.location.search).toBe('?robo=excelsior&etapa=previa');
  });

  it('clicar no número abre o pipeline com os textos da regra 3 e da reconciliação', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 2, pronto: 1, previa: 1, esperando: 1 },
    });
    api.filas.excelsior = [
      itemFila({
        par_id: 'fd-1',
        pedido_id: 'ped-10',
        protocolo: 'CAD-0010',
        corretora: 'Corretora Alfa',
        etapa: 'falta_dado',
        faltas: ['aceite', 'socios', 'documento:cartao_cnpj', 'documento:socio_rg'],
      }),
      itemFila({
        par_id: 'fd-2',
        pedido_id: 'ped-11',
        protocolo: 'CAD-0011',
        corretora: 'Corretora Beta',
        etapa: 'falta_dado',
        faltas: ['conferencia'],
      }),
      itemFila({
        par_id: 'pr-1',
        pedido_id: 'ped-12',
        protocolo: 'CAD-0012',
        corretora: 'Corretora Gama',
        etapa: 'pronto',
      }),
      itemFila({
        par_id: 'pv-1',
        pedido_id: 'ped-13',
        protocolo: 'CAD-0013',
        corretora: 'Corretora Delta',
        etapa: 'previa',
      }),
      itemFila({
        par_id: 'es-1',
        pedido_id: 'ped-14',
        protocolo: 'CAD-0014',
        corretora: 'Corretora Épsilon',
        etapa: 'esperando',
        motivo: 'envio_sem_reconciliacao',
      }),
    ];

    api.montar('gestor');
    const exc = await encontrarCartao('Excelsior');
    fireEvent.click(within(exc).getByRole('link', { name: /2\s*Falta dado ou documento/i }));

    const coluna = await screen.findByRole('region', { name: 'Falta dado ou documento' });
    expect(
      await within(coluna).findByText(
        'Aceite do termo da seguradora, Cadastro dos sócios, Cartão CNPJ e RG de sócio.',
      ),
    ).toBeInTheDocument();
    expect(
      within(coluna).getByText('Está completo. Confira e marque como pronto para envio.'),
    ).toBeInTheDocument();
    // Nenhum código técnico cru exposto
    expect(within(coluna).queryByText(/documento:cartao_cnpj/)).toBeNull();
    expect(within(coluna).queryByText(/documento:socio_rg/)).toBeNull();

    // Coluna Prévia para aprovar: apenas link para abrir o pedido, nunca aprova ali
    const previa = screen.getByRole('region', { name: 'Prévia para aprovar' });
    const linkPrevia = within(previa).getByRole('link', { name: 'Abrir o pedido para aprovar' });
    expect(linkPrevia).toHaveAttribute('href', '/cadastros/pedidos/ped-13');
    expect(screen.queryByRole('button', { name: /Aprovar/i })).toBeNull();

    // Coluna Esperando a seguradora com envio sem reconciliação
    const esperando = screen.getByRole('region', { name: 'Esperando a seguradora' });
    expect(
      within(esperando).getByText('Confirme com a seguradora se o envio chegou.'),
    ).toBeInTheDocument();
  });

  it('gerar link avisa antes que o anterior deixa de valer, lida com clipboard negado e nunca grava em localStorage ou log', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 1, pronto: 0, previa: 0, esperando: 0 },
    });
    api.filas.excelsior = [
      itemFila({
        par_id: 'fd-1',
        pedido_id: 'ped-77',
        protocolo: 'CAD-0077',
        corretora: 'Corretora Link Teste',
        etapa: 'falta_dado',
        faltas: ['documento:contrato_social'],
      }),
    ];

    // Simula área de transferência negada
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: vi.fn().mockRejectedValue(new Error('Permissão negada')),
      },
    });
    const logSpy = vi.spyOn(console, 'log');
    const infoSpy = vi.spyOn(console, 'info');
    const warnSpy = vi.spyOn(console, 'warn');

    api.montar('administrativo');
    const exc = await encontrarCartao('Excelsior');
    fireEvent.click(within(exc).getByRole('link', { name: /1\s*Falta dado ou documento/i }));

    const coluna = await screen.findByRole('region', { name: 'Falta dado ou documento' });
    fireEvent.click(await within(coluna).findByRole('button', { name: 'Gerar link de completar' }));

    // Ainda NÃO chamou a API antes da confirmação
    expect(api.total('/cadastros/pedidos/ped-77/link', 'POST')).toBe(0);
    expect(
      within(coluna).getByText(/Gerar um novo link faz o link anterior deixar de valer/i),
    ).toBeInTheDocument();

    // Cancelar não gera link
    fireEvent.click(within(coluna).getByRole('button', { name: 'Cancelar' }));
    expect(api.total('/cadastros/pedidos/ped-77/link', 'POST')).toBe(0);

    // Confirmar gera o link e mostra campo para cópia manual quando clipboard falha
    fireEvent.click(within(coluna).getByRole('button', { name: 'Gerar link de completar' }));
    fireEvent.click(within(coluna).getByRole('button', { name: 'Confirmar e gerar link' }));

    const campo = await within(coluna).findByRole('textbox', {
      name: /Link de completar para Corretora Link Teste/,
    });
    expect(campo).toHaveValue('https://portal.exemplo.local/completar/ped-77-token-ficticio');
    expect(
      within(coluna).getByText(/Não foi possível copiar automaticamente/i),
    ).toBeInTheDocument();
    expect(api.total('/cadastros/pedidos/ped-77/link', 'POST')).toBe(1);

    // Nunca guarda em localStorage/sessionStorage nem loga o link/token
    expect(JSON.stringify(localStorage)).not.toContain('token-ficticio');
    expect(JSON.stringify(sessionStorage)).not.toContain('token-ficticio');
    for (const spy of [logSpy, infoSpy, warnSpy]) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain('token-ficticio');
    }
  });

  it('pausado ou sem pedido pronto desliga o botão Disparar com o motivo visível ao lado', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 5, pronto: 0, previa: 1, esperando: 2 },
    });
    mudar('mapfre', {
      etapas: { falta_dado: 1, pronto: 3, previa: 0, esperando: 0 },
      pausado_motivo: 'Seguradora não está aceitando cadastro.',
    });

    api.montar('gestor');
    const exc = await encontrarCartao('Excelsior');
    const btnExc = within(exc).getByRole('button', { name: 'Disparar Excelsior' });
    expect(btnExc).toBeDisabled();
    expect(btnExc).toHaveAccessibleDescription('Sem pedido pronto para disparar.');
    expect(within(exc).getByText('Sem pedido pronto para disparar.')).toBeInTheDocument();

    const mapfre = await encontrarCartao('MAPFRE');
    const btnMapfre = within(mapfre).getByRole('button', { name: 'Disparar MAPFRE' });
    expect(btnMapfre).toBeDisabled();
    expect(btnMapfre).toHaveAccessibleDescription(
      'Disparo pausado: Seguradora não está aceitando cadastro.',
    );
  });

  it('janela Disparar traz aviso literal, manda só os marcados, acompanha por pedido e nunca chama rota de envio', async () => {
    mudar('bradesco_cadastro', {
      etapas: { falta_dado: 0, pronto: 3, previa: 0, esperando: 0 },
    });
    api.filas.bradesco_cadastro = [
      itemFila({ par_id: 'par-a', pedido_id: 'ped-a', protocolo: 'BR-0001', corretora: 'Alfa Seguros', etapa: 'pronto' }),
      itemFila({ par_id: 'par-b', pedido_id: 'ped-b', protocolo: 'BR-0002', corretora: 'Beta Seguros', etapa: 'pronto' }),
      itemFila({ par_id: 'par-c', pedido_id: 'ped-c', protocolo: 'BR-0003', corretora: 'Gama Seguros', etapa: 'pronto' }),
    ];

    api.disparar = (_robo, parIds) => {
      api.filas.bradesco_cadastro = [
        itemFila({ par_id: 'par-a', pedido_id: 'ped-a', protocolo: 'BR-0001', corretora: 'Alfa Seguros', etapa: 'previa', situacao: 'previa_pronta' }),
        itemFila({ par_id: 'par-b', pedido_id: 'ped-b', protocolo: 'BR-0002', corretora: 'Beta Seguros', etapa: 'pronto', situacao: 'esperando' }),
      ];
      return json(
        {
          disparados: 1,
          ignorados: [
            {
              par_id: parIds?.find((id) => id === 'par-c') ?? 'par-c',
              motivo: 'par_nao_encontrado',
            },
          ],
        },
        202,
      );
    };

    api.montar('gestor');
    const card = await encontrarCartao('Bradesco');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Bradesco' }));

    const janela = await screen.findByRole('dialog', { name: 'Disparar Bradesco' });
    expect(
      within(janela).getByText(
        'O robô vai preencher o site da seguradora e parar na prévia. Nada é enviado.',
      ),
    ).toBeInTheDocument();

    const checkAlfa = within(janela).getByRole('checkbox', { name: /Alfa Seguros/ });
    const checkBeta = within(janela).getByRole('checkbox', { name: /Beta Seguros/ });
    const checkGama = within(janela).getByRole('checkbox', { name: /Gama Seguros/ });
    expect(checkAlfa).toBeChecked();
    expect(checkBeta).toBeChecked();
    expect(checkGama).toBeChecked();

    // Desmarca Beta: deve enviar apenas par-a e par-c
    fireEvent.click(checkBeta);
    expect(checkBeta).not.toBeChecked();

    const btnConfirmar = within(janela).getByRole('button', { name: 'Confirmar disparo (2)' });
    fireEvent.click(btnConfirmar);

    await waitFor(() =>
      expect(api.disparos()).toEqual([
        { robo: 'bradesco_cadastro', parIds: ['par-a', 'par-c'] },
      ]),
    );

    // Andamento por pedido: par-a com prévia pronta e par-c ignorado com motivo claro
    expect(await within(janela).findByText('Prévia pronta')).toBeInTheDocument();
    expect(within(janela).getByText('Ignorado')).toBeInTheDocument();
    expect(
      within(janela).getByText('o pedido mudou de etapa ou não está mais disponível'),
    ).toBeInTheDocument();
    expect(within(janela).queryByText('par_nao_encontrado')).toBeNull();

    // Nenhuma chamada a qualquer rota de envio/aprovação
    expect(
      api.chamadas.some((c) => /\/(enviar|finalizar|aprovar|confirmar-envio)\b/i.test(c)),
    ).toBe(false);
  });

  it('teclado: prende Tab/Shift+Tab dentro da janela, Esc fecha e devolve o foco ao gatilho', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 },
    });
    api.filas.excelsior = [
      itemFila({ par_id: 'par-1', pedido_id: 'ped-1', protocolo: 'EX-0001', corretora: 'Corretora Foco', etapa: 'pronto' }),
    ];

    api.montar('gestor');
    const exc = await encontrarCartao('Excelsior');
    const gatilhoDisparo = within(exc).getByRole('button', { name: 'Disparar Excelsior' });
    gatilhoDisparo.focus();
    fireEvent.click(gatilhoDisparo);

    const janela = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    await waitFor(() => expect(janela.contains(document.activeElement)).toBe(true));

    // Testa armadilha de Tab no último e primeiro elemento focável
    const focaveis = Array.from(
      janela.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled])'),
    );
    expect(focaveis.length).toBeGreaterThan(2);
    const primeiro = focaveis[0]!;
    const ultimo = focaveis[focaveis.length - 1]!;

    ultimo.focus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(primeiro).toHaveFocus();

    primeiro.focus();
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(ultimo).toHaveFocus();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(gatilhoDisparo).toHaveFocus();
  });

  it('Review Focus 5: API sem campos novos ou consulta fora do ar mostra erro só no bloco afetado e o resto segue', async () => {
    // Suhai vem como API antiga sem `etapas` nem `sete_dias`
    api.cartoes = api.cartoes.map((c) => {
      const item = c as Cartao;
      if (item.robo === 'suhai') {
        const semCamposNovos: Record<string, unknown> = { ...item };
        delete semCamposNovos.etapas;
        delete semCamposNovos.sete_dias;
        return semCamposNovos;
      }
      if (item.robo === 'excelsior') {
        return { ...item, etapas: { falta_dado: 1, pronto: 2, previa: 0, esperando: 0 } };
      }
      return item;
    });
    // MAPFRE está com /fila fora do ar (500) e Bradesco retorna /fila no formato antigo sem `etapa`/`faltas`
    api.falhas['/robos/mapfre/fila'] = 500;
    api.falhas['/robos/suhai/rodadas'] = 500;
    api.filas.excelsior = [itemFila({ par_id: 'ex-1' })];
    api.filas.bradesco_cadastro = [{ par_id: 'velho', pedido_id: 'p1', protocolo: 'V-1', corretora: 'Antiga' }];

    api.montar('gestor');

    const suhai = await encontrarCartao('Suhai');
    expect(
      within(suhai).getByText('Não foi possível carregar as etapas dos pedidos deste robô.'),
    ).toBeInTheDocument();
    expect(within(suhai).getByText(/dados indisponíveis no momento/)).toBeInTheDocument();
    expect(within(suhai).getByText(/Não foi possível carregar as rodadas/)).toBeInTheDocument();

    // Excelsior continua funcionando normalmente ao lado
    const exc = await encontrarCartao('Excelsior');
    expect(within(exc).getByRole('button', { name: 'Disparar Excelsior' })).toBeEnabled();

    // MAPFRE (500 em /fila) e Bradesco (formato antigo) mostram erro no pipeline sem quebrar a tela
    const mapfre = await encontrarCartao('MAPFRE');
    fireEvent.click(within(mapfre).getByRole('link', { name: /0\s*Falta dado ou documento/i }));
    expect(
      await screen.findByText('Não foi possível carregar os pedidos de MAPFRE.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Bradesco/ }));
    expect(
      await screen.findByText('Não foi possível carregar os pedidos de Bradesco.'),
    ).toBeInTheDocument();
  });

  it('erro global em /robos mostra alerta com Tentar de novo', async () => {
    api.falhas['/robos'] = 500;
    api.montar('gestor');
    expect(await screen.findByText('Não foi possível carregar os robôs.')).toBeInTheDocument();

    delete api.falhas['/robos'];
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await encontrarCartao('Excelsior')).toBeInTheDocument();
  });

  it('com leituras vazias, identifica cada seção sem dados e não oferece disparo', async () => {
    api.cartoes = [];
    api.montar('administrativo');

    expect(await screen.findByRole('heading', { name: 'Nenhuma prioridade nas leituras' })).toBeInTheDocument();
    expect(screen.getByText('Nenhuma rotina de saúde disponível.')).toBeInTheDocument();
    expect(screen.getByText('Nenhum robô de seguradora disponível.')).toBeInTheDocument();
    expect(screen.getByText('Nenhuma coleta disponível.')).toBeInTheDocument();
    expect(screen.getByText('Nenhuma leitura disponível.')).toBeInTheDocument();
    expect(screen.getByText('Nenhuma rotina disponível.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Disparar/i })).toBeNull();
  });

  it('suspende o sinal de Tudo em dia quando os cartões ficam desatualizados e o recupera na próxima leitura', async () => {
    api.montar('gestor');
    expect(await screen.findByRole('heading', { name: 'Tudo em dia' })).toBeInTheDocument();

    api.falhas['/robos'] = 500;
    fireEvent(document, new Event('visibilitychange'));
    expect(await screen.findByText('Prioridades aguardam uma visão atualizada dos robôs.')).toHaveRole('status');
    expect(screen.queryByRole('heading', { name: 'Tudo em dia' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Excelsior', level: 3 })).toBeInTheDocument();

    delete api.falhas['/robos'];
    fireEvent(document, new Event('visibilitychange'));
    expect(await screen.findByRole('heading', { name: 'Tudo em dia' })).toBeInTheDocument();
  });

  it('disparo pelo painel exige seleção e confirmação e Cancelar não faz solicitação', async () => {
    mudar('excelsior', { etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 } });
    api.filas.excelsior = [itemFila({ par_id: 'pedido-teste' })];
    api.montar('administrativo');

    const card = await encontrarCartao('Excelsior');
    fireEvent.click(within(card).getByRole('button', { name: 'Disparar Excelsior' }));
    const janela = within(await screen.findByRole('dialog', { name: 'Disparar Excelsior' }));
    expect(janela.getByRole('button', { name: 'Confirmar disparo (1)' })).toBeEnabled();
    fireEvent.click(janela.getByRole('checkbox'));
    expect(janela.getByRole('button', { name: 'Confirmar disparo (0)' })).toBeDisabled();
    fireEvent.click(janela.getByRole('button', { name: 'Cancelar' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.disparos()).toEqual([]);
  });

  it('papel comercial vê a lista de históricos sem consultar /robos', async () => {
    api.montar('comercial');
    expect(await screen.findByRole('link', { name: 'Excelsior' })).toHaveAttribute(
      'href',
      '/robos/excelsior',
    );
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('atualiza a cada 5 s mesmo sem disparo em curso, pausa com aba escondida e atualiza ao voltar', async () => {
    vi.useFakeTimers();
    mudar('suhai', {
      etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 },
    });
    api.filas.suhai = [itemFila({ par_id: 'p-1', etapa: 'pronto', situacao: 'esperando' })];

    api.montar('gestor');
    await avancar(50);
    expect(api.total('/robos/visao')).toBe(1);
    expect(api.total('/robos')).toBe(0);
    expect(api.chamadas.some((c) => /\/robos\/[^/]+\/(fila|rodadas)/.test(c))).toBe(false);
    await avancar(4_000);
    expect(api.total('/robos/visao')).toBe(1);
    await avancar(1_000);
    expect(api.total('/robos/visao')).toBe(2);

    // Aba escondida: não consulta durante os ciclos; ao voltar, atualiza na hora
    let escondida = true;
    const descOriginal = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => escondida });
    try {
      document.dispatchEvent(new Event('visibilitychange'));
      await avancar(60_000);
      expect(api.total('/robos/visao')).toBe(2);

      escondida = false;
      document.dispatchEvent(new Event('visibilitychange'));
      await avancar(50);
      expect(api.total('/robos/visao')).toBe(3);
    } finally {
      if (descOriginal) Object.defineProperty(Document.prototype, 'hidden', descOriginal);
      delete (document as unknown as { hidden?: boolean }).hidden;
    }

    api.disparar = () => {
      api.filas.suhai = [itemFila({ par_id: 'p-1', etapa: 'pronto', situacao: 'rodando' })];
      return json({ disparados: 1, ignorados: [] }, 202);
    };

    const suhai = screen.getByRole('heading', { name: 'Suhai', level: 3 }).closest('article')!;
    fireEvent.click(within(suhai).getByRole('button', { name: 'Disparar Suhai' }));
    await avancar(20);
    const janela = screen.getByRole('dialog', { name: 'Disparar Suhai' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    await avancar(50);

    const antes = api.total('/robos/visao');
    await avancar(5_000);
    expect(api.total('/robos/visao')).toBe(antes + 1);
  });

  it('fila exibe falta divergencia e motivos divergencia_bloqueia e enviado_por_fora em português', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 1, pronto: 2, previa: 0, esperando: 0 },
    });
    api.filas.excelsior = [
      itemFila({
        par_id: 'fd-div',
        pedido_id: 'ped-div',
        protocolo: 'EQP-0100',
        corretora: 'Corretora Divergente',
        etapa: 'falta_dado',
        faltas: ['divergencia'],
      }),
      itemFila({
        par_id: 'pr-div',
        pedido_id: 'ped-pr1',
        protocolo: 'EQP-0101',
        corretora: 'Corretora Bloqueada',
        etapa: 'pronto',
      }),
      itemFila({
        par_id: 'pr-fora',
        pedido_id: 'ped-pr2',
        protocolo: 'EQP-0102',
        corretora: 'Corretora Por Fora',
        etapa: 'pronto',
      }),
    ];
    api.disparar = () =>
      json(
        {
          disparados: 0,
          ignorados: [
            { par_id: 'pr-div', motivo: 'divergencia_bloqueia' },
            { par_id: 'pr-fora', motivo: 'enviado_por_fora' },
          ],
        },
        202,
      );

    api.montar('gestor');
    const exc = await encontrarCartao('Excelsior');
    fireEvent.click(within(exc).getByRole('button', { name: 'Disparar Excelsior' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (2)' }));

    expect(
      await within(janela).findByText(/há divergência de CNPJ ou situação na Receita/),
    ).toBeInTheDocument();
    expect(within(janela).getByText(/enviado por fora do CRM/)).toBeInTheDocument();
    expect(within(janela).queryByText('divergencia_bloqueia')).toBeNull();
    expect(within(janela).queryByText('enviado_por_fora')).toBeNull();

    fireEvent.click(within(janela).getByRole('button', { name: 'Fechar' }));
    fireEvent.click(within(exc).getByRole('link', { name: /1\s*Falta dado ou documento/i }));
    const coluna = await screen.findByRole('region', { name: 'Falta dado ou documento' });
    expect(
      await within(coluna).findByText('Divergência de CNPJ ou situação na Receita.'),
    ).toBeInTheDocument();
  });
});

describe('Utilitários da spec 035', () => {
  it('quando() formata no fuso de São Paulo', () => {
    const agora = new Date('2026-12-15T01:30:00Z');
    expect(quando('2026-12-14T14:06:00Z', agora)).toBe('Hoje, 11:06');
    expect(quando('2026-12-14T02:00:00Z', agora)).toBe('Ontem, 23:00');
    expect(quando('2026-12-10T09:00:00Z', agora)).toBe('10/12, 06:00');
  });

  it('formatarVersaoRobo cobre atual, antiga e nula sem desvio de fuso', () => {
    expect(formatarVersaoRobo({ codigo: 'bb65b70', data: '2026-12-15', atual: true }).texto).toBe(
      'Versão bb65b70, de 15/12',
    );
    expect(formatarVersaoRobo({ codigo: 'bb65b70', data: '2026-12-15', atual: false }).texto).toBe(
      'Versão antiga: precisa reiniciar',
    );
    expect(formatarVersaoRobo(null).texto).toBe('Versão não informada');
  });

  it('descreverFaltas traduz todos os códigos da regra 3 sem código técnico', () => {
    expect(descreverFaltas(['conferencia'])).toBe(
      'Está completo. Confira e marque como pronto para envio.',
    );
    expect(descreverFaltas([])).toBe(
      'Está completo. Confira e marque como pronto para envio.',
    );
    expect(descreverFaltas(['confirmar_planilha'])).toBe(
      "A planilha dizia 'em processo'. Confirme se o cadastro já foi iniciado na seguradora.",
    );
    expect(descreverFaltas(['aceite', 'socios', 'confirmar_planilha'])).toBe(
      "Aceite do termo da seguradora e Cadastro dos sócios. A planilha dizia 'em processo'. Confirme se o cadastro já foi iniciado na seguradora.",
    );
    expect(descreverFaltas(['aceite', 'documento:comprovante_susep'])).toBe(
      'Aceite do termo da seguradora e Comprovante SUSEP.',
    );
    expect(descreverFaltas(['divergencia'])).toBe(
      'Divergência de CNPJ ou situação na Receita.',
    );
    expect(descreverFaltas(['aceite', 'divergencia'])).toBe(
      'Aceite do termo da seguradora e Divergência de CNPJ ou situação na Receita.',
    );
  });

  it('motivoFila traduz divergencia_bloqueia e enviado_por_fora em português sem código cru', () => {
    const div = motivoFila('divergencia_bloqueia', 'excelsior', {});
    expect(div).toContain('divergência');
    expect(div).not.toContain('divergencia_bloqueia');
    expect(div).not.toContain('não catalogado');

    const porFora = motivoFila('enviado_por_fora', 'bradesco_cadastro', {});
    expect(porFora).toContain('enviado por fora');
    expect(porFora).not.toContain('enviado_por_fora');
    expect(porFora).not.toContain('não catalogado');
  });

  it.each([
    ['prévia: 1 par, previa_pronta', 'ok', 'Preparou a prévia de 1 pedido.'],
    ['envio: 1 par, erro', 'erro', 'Não concluiu o envio de 1 pedido aprovado.'],
    ['canário: 4 de 4 ok', 'ok', 'O site abriu e continua igual.'],
  ] as const)('fraseRodada traduz "%s"', (resumo, resultado, esperado) => {
    expect(fraseRodada({ resumo, resultado })).toBe(esperado);
  });
});
