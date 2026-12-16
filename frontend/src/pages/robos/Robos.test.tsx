import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Cartao, NomeRobo } from './api';
import { ApiDeTeste, iso, itemFila, json, rodada } from './apiDeTeste';
import { descreverFaltas, formatarVersaoRobo, fraseRodada, quando } from './robosUtils';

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
  it('mostra carregando, cartões das 4 seguradoras, rotinas menores, versões, 7 dias e última falha sem meta semanal nem sequência', async () => {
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
    expect(await screen.findByRole('status', { name: 'Carregando robôs' })).toBeInTheDocument();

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
    const cartoesTriagem = within(secao).getAllByRole('article');
    expect(cartoesTriagem).toHaveLength(3);
    expect(cartoesTriagem[0]).toHaveTextContent('Bradesco falhou na última rodada');
    expect(cartoesTriagem[1]).toHaveTextContent('2 prévias para aprovar');
    expect(cartoesTriagem[2]).toHaveTextContent('Suhai precisa reiniciar');

    fireEvent.click(within(secao).getByRole('button', { name: 'Ver prévias para aprovar' }));
    const gaveta = await screen.findByRole('dialog', { name: /Excelsior · Prévia para aprovar/ });
    expect(within(gaveta).getByText('EX-0099')).toBeInTheDocument();
  });

  it('clicar no número abre a lista da etapa, permite trocar de aba e mostra textos da regra 3 e reconciliação', async () => {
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
    fireEvent.click(within(exc).getByRole('button', { name: /2\s*Falta dado ou documento/i }));

    const gaveta = await screen.findByRole('dialog', {
      name: 'Excelsior · Falta dado ou documento',
    });
    expect(
      within(gaveta).getByText(
        'Aceite do termo da seguradora, Cadastro dos sócios, Cartão CNPJ e RG de sócio.',
      ),
    ).toBeInTheDocument();
    expect(
      within(gaveta).getByText('Está completo. Confira e marque como pronto para envio.'),
    ).toBeInTheDocument();
    // Nenhum código técnico cru exposto
    expect(within(gaveta).queryByText(/documento:cartao_cnpj/)).toBeNull();
    expect(within(gaveta).queryByText(/documento:socio_rg/)).toBeNull();

    // Aba Prévia para aprovar: apenas link para abrir o pedido, nunca aprova ali
    fireEvent.click(within(gaveta).getByRole('tab', { name: /Prévia para aprovar \(1\)/ }));
    const linkPrevia = within(gaveta).getByRole('link', { name: 'Abrir o pedido para aprovar' });
    expect(linkPrevia).toHaveAttribute('href', '/cadastros/pedidos/ped-13');
    expect(within(gaveta).queryByRole('button', { name: /Aprovar/i })).toBeNull();

    // Aba Esperando a seguradora com envio sem reconciliação
    fireEvent.click(within(gaveta).getByRole('tab', { name: /Esperando a seguradora \(1\)/ }));
    expect(
      within(gaveta).getByText('Confirme com a seguradora se o envio chegou.'),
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
    fireEvent.click(within(exc).getByRole('button', { name: /1\s*Falta dado ou documento/i }));

    const gaveta = await screen.findByRole('dialog');
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Gerar link de completar' }));

    // Ainda NÃO chamou a API antes da confirmação
    expect(api.total('/cadastros/pedidos/ped-77/link', 'POST')).toBe(0);
    expect(
      within(gaveta).getByText(/Gerar um novo link faz o link anterior deixar de valer/i),
    ).toBeInTheDocument();

    // Cancelar não gera link
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Cancelar' }));
    expect(api.total('/cadastros/pedidos/ped-77/link', 'POST')).toBe(0);

    // Confirmar gera o link e mostra campo para cópia manual quando clipboard falha
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Gerar link de completar' }));
    fireEvent.click(within(gaveta).getByRole('button', { name: 'Confirmar e gerar link' }));

    const campo = await within(gaveta).findByRole('textbox', {
      name: /Link de completar para Corretora Link Teste/,
    });
    expect(campo).toHaveValue('https://portal.exemplo.local/completar/ped-77-token-ficticio');
    expect(
      within(gaveta).getByText(/Não foi possível copiar automaticamente/i),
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

  it('teclado: prende Tab/Shift+Tab dentro do painel, Esc fecha o topo e devolve o foco ao gatilho', async () => {
    mudar('excelsior', {
      etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 },
    });
    api.filas.excelsior = [
      itemFila({ par_id: 'par-1', pedido_id: 'ped-1', protocolo: 'EX-0001', corretora: 'Corretora Foco', etapa: 'pronto' }),
    ];

    api.montar('gestor');
    const exc = await encontrarCartao('Excelsior');
    const botaoEtapa = within(exc).getByRole('button', { name: /1\s*Pronto para disparar/i });
    botaoEtapa.focus();
    expect(botaoEtapa).toHaveFocus();

    fireEvent.click(botaoEtapa);
    const gaveta = await screen.findByRole('dialog', {
      name: 'Excelsior · Pronto para disparar',
    });
    await waitFor(() => expect(gaveta.contains(document.activeElement)).toBe(true));

    // Testa armadilha de Tab no último e primeiro elemento focável
    const focaveis = Array.from(
      gaveta.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled])'),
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

    // Abre a janela Disparar por cima da gaveta: Esc fecha só o topo e devolve foco ao botão da gaveta
    const gatilhoDisparo = within(gaveta).getByRole('button', { name: 'Disparar Excelsior' });
    gatilhoDisparo.focus();
    fireEvent.click(gatilhoDisparo);

    const janelaDisparo = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    await waitFor(() => expect(janelaDisparo.contains(document.activeElement)).toBe(true));

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Disparar Excelsior' })).toBeNull(),
    );
    expect(gatilhoDisparo).toHaveFocus();

    // Segundo Esc fecha a gaveta e devolve o foco ao botão do cartão
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(botaoEtapa).toHaveFocus();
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

    // MAPFRE (500 em /fila) mostra erro dentro da gaveta sem derrubar a página
    const mapfre = await encontrarCartao('MAPFRE');
    fireEvent.click(within(mapfre).getByRole('button', { name: /0\s*Falta dado ou documento/i }));
    const gavetaMapfre = await screen.findByRole('dialog');
    expect(
      within(gavetaMapfre).getByText('Não foi possível carregar os pedidos deste robô.'),
    ).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    // Bradesco (formato antigo em /fila) também mostra erro na gaveta sem quebrar
    const bradesco = await encontrarCartao('Bradesco');
    fireEvent.click(within(bradesco).getByRole('button', { name: /0\s*Pronto para disparar/i }));
    const gavetaBradesco = await screen.findByRole('dialog');
    expect(
      within(gavetaBradesco).getByText('Não foi possível carregar os pedidos deste robô.'),
    ).toBeInTheDocument();
  });

  it('erro global em /robos mostra alerta com Tentar de novo; comercial vê acesso restrito', async () => {
    api.falhas['/robos'] = 500;
    api.montar('gestor');
    expect(await screen.findByText('Não foi possível carregar os robôs.')).toBeInTheDocument();

    delete api.falhas['/robos'];
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await encontrarCartao('Excelsior')).toBeInTheDocument();
  });

  it('papel comercial vê acesso restrito sem consultar /robos', async () => {
    api.montar('comercial');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('atualiza a cada 30 s e acelera para 5 s enquanto há disparo em andamento', async () => {
    vi.useFakeTimers();
    mudar('suhai', {
      etapas: { falta_dado: 0, pronto: 1, previa: 0, esperando: 0 },
    });
    api.filas.suhai = [itemFila({ par_id: 'p-1', etapa: 'pronto', situacao: 'esperando' })];

    api.montar('gestor');
    await avancar(50);
    expect(api.total('/robos')).toBe(1);
    await avancar(29_000);
    expect(api.total('/robos')).toBe(1);
    await avancar(1_000);
    expect(api.total('/robos')).toBe(2);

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

    const antes = api.total('/robos');
    await avancar(5_000);
    expect(api.total('/robos')).toBe(antes + 1);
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
  });

  it.each([
    ['prévia: 1 par, previa_pronta', 'ok', 'Preparou a prévia de 1 pedido.'],
    ['envio: 1 par, erro', 'erro', 'Não concluiu o envio de 1 pedido aprovado.'],
    ['canário: 4 de 4 ok', 'ok', 'O site abriu e continua igual.'],
  ] as const)('fraseRodada traduz "%s"', (resumo, resultado, esperado) => {
    expect(fraseRodada({ resumo, resultado })).toBe(esperado);
  });
});
