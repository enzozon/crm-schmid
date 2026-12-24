import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Cartao, NomeRobo } from './api';
import { ApiDeTeste, cartao, erroRobo, iso, itemFila, rodada } from './apiDeTeste';

let api: ApiDeTeste;

const CAPTCHA = {
  titulo: 'Bloqueio por confirmação visual',
  explicacao: 'O portal pediu confirmação humana antes de avançar.',
  acao: 'Conclua o acesso manual e dispare de novo.',
};

function mudar(robo: NomeRobo, extra: Partial<Cartao>) {
  api.cartoes = api.cartoes.map((c) =>
    typeof c === 'object' && c !== null && (c as Cartao).robo === robo
      ? { ...(c as Cartao), ...extra }
      : c,
  );
}

beforeEach(() => {
  api = new ApiDeTeste();
  api.cartoes = [
    cartao('excelsior', {
      etapas: { falta_dado: 2, pronto: 1, previa: 1, esperando: 3 },
      sete_dias: { preparados: 5, enviados: 2, falhas: 1 },
    }),
    cartao('canario'),
    cartao('backup'),
  ];
  api.filas.excelsior = [
    itemFila({ par_id: 'p-1', pedido_id: 'ped-1', protocolo: 'EX-0001', corretora: 'Corretora Alfa', etapa: 'pronto' }),
    itemFila({ par_id: 'p-2', pedido_id: 'ped-2', protocolo: 'EX-0002', corretora: 'Corretora Beta', etapa: 'falta_dado', faltas: ['aceite'] }),
  ];
  api.rodadas.excelsior = [
    rodada({
      id: 'r-1',
      resultado: 'erro',
      resumo: 'prévia: 1 par, erro',
      motivo: 'captcha',
      motivo_info: CAPTCHA,
      prints: 2,
    }),
    rodada({
      id: 'r-2',
      terminada_em: iso(60),
      resultado: 'parcial',
      resumo: 'envio: 1 par, erro',
      prints: 1,
    }),
    rodada({
      id: 'r-3',
      terminada_em: iso(120),
      resultado: 'ok',
      prints: 0,
    }),
    rodada({
      id: 'r-4',
      terminada_em: iso(240),
      resultado: 'ok',
      // Mesmo se vier prints > 0, a 4ª rodada não busca nem mostra prints
      prints: 2,
    }),
  ];
  api.erros = [
    erroRobo({
      id: 'f-1',
      robo: 'excelsior',
      codigo: 'banco_nao_encontrado',
      tipo: 'dado',
      resolvida: false,
      pedido_id: 'ped-1',
      protocolo: 'EX-0001',
      corretora: 'Corretora Alfa',
      em: iso(25),
    }),
    erroRobo({
      id: 'f-2',
      robo: 'excelsior',
      codigo: 'segunda_etapa_nao_abriu',
      tipo: 'tecnico',
      resolvida: true,
      pedido_id: 'ped-2',
      protocolo: 'EX-0002',
      corretora: 'Corretora Beta',
      em: iso(180),
    }),
  ];
  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => 'blob:http://localhost/print-ficticio');
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('Página do robô (/robos/:robo — spec 035 tarefa 5)', () => {
  it('rodada com campos lista cada um e leva ao pedido (#362)', async () => {
    api.rodadas.excelsior = [
      rodada({
        id: 'r-1',
        resultado: 'erro',
        motivo: 'formato_invalido',
        prints: 1,
        detalhe: { pedido_id: 'ped-1' },
        campos: [
          { campo: 'inscricao', rotulo: 'Inscrição municipal', problema: 'só letras e números', como_corrigir: 'Corrija em Editar dados.' },
          { campo: 'email', rotulo: 'E-mail', problema: 'endereço incompleto', como_corrigir: 'Corrija em Editar dados.' },
        ],
      }),
    ];
    api.montar('gestor', '/robos/excelsior');
    expect(await screen.findByText('Inscrição municipal: só letras e números')).toBeInTheDocument();
    expect(screen.getByText('E-mail: endereço incompleto')).toBeInTheDocument();
    expect(screen.getAllByText(/Corrija em Editar dados\./)).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Abrir pedido' })).toHaveAttribute('href', '/cadastros/pedidos/ped-1');
  });

  it.each([
    [
      'atual',
      { codigo: 'bb65b70', data: '2026-12-15', atual: true },
      'Versão bb65b70, de 15/12',
    ],
    [
      'antiga',
      { codigo: '1234abc', data: '2026-12-01', atual: false },
      'Versão antiga: precisa reiniciar',
    ],
    ['não informada', null, 'Versão não informada'],
  ] as const)('exibe versão %s exatamente como na spec', async (_caso, versao, textoEsperado) => {
    mudar('excelsior', { versao });
    api.montar('gestor', '/robos/excelsior');

    await screen.findByRole('status', { name: 'Carregando o robô' }); // pode sumir antes de um segundo expect
    const resumo = await screen.findByRole('article', { name: 'Excelsior' });
    expect(within(resumo).getByText(textoEsperado)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Passo a passo do robô' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Voltar para robôs' })).toHaveAttribute('href', '/robos');
  });

  it.each([
    ['2026-01-05T13:30:00Z', 'Última prévia pronta: 05/01, 10:30'],
    [null, 'Última prévia pronta: nenhuma ainda'],
  ])('mostra a última prévia pronta da seguradora (%s)', async (ultima_previa_em, texto) => {
    mudar('excelsior', { ultima_previa_em });
    api.montar('gestor', '/robos/excelsior');
    expect(await screen.findByRole('article', { name: 'Excelsior' })).toHaveTextContent(texto);
  });

  it('filtra Falhas de 30 dias entre Todas, Abertas e Resolvidas incluindo tipo dado (todos=true) sem expor código técnico', async () => {
    api.diagnostico = {
      causa: 'layout_mudou',
      explicacao_pt: 'O botão Próximo mudou de seletor.',
      seletor_sugerido: '#btnAvancar',
      confianca: 0.88,
      elemento_provavel: { nome: 'Enviar', tipo: 'botao', alerta_envio: true },
    };
    api.montar('gestor', '/robos/excelsior');

    const secao = await screen.findByRole('region', { name: 'Falhas de 30 dias' });
    await waitFor(() =>
      expect(api.chamadas.some((c) => c.includes('/robos/erros?') && c.includes('todos=true'))).toBe(
        true,
      ),
    );

    const btnTodas = within(secao).getByRole('button', { name: 'Todas (2)' });
    const btnAbertas = within(secao).getByRole('button', { name: 'Abertas (1)' });
    const btnResolvidas = within(secao).getByRole('button', { name: 'Resolvidas (1)' });
    expect(btnTodas).toHaveAttribute('aria-pressed', 'true');

    expect(within(secao).getByText('Corretora Alfa · EX-0001')).toHaveAttribute(
      'href',
      '/cadastros/pedidos/ped-1',
    );
    expect(within(secao).getByText('Corretora Beta · EX-0002')).toBeInTheDocument();
    expect(within(secao).queryByText('banco_nao_encontrado')).toBeNull();
    expect(within(secao).queryByText('segunda_etapa_nao_abriu')).toBeNull();

    // Filtra apenas Abertas
    fireEvent.click(btnAbertas);
    expect(btnAbertas).toHaveAttribute('aria-pressed', 'true');
    expect(within(secao).getByText('Corretora Alfa · EX-0001')).toBeInTheDocument();
    expect(within(secao).queryByText('Corretora Beta · EX-0002')).toBeNull();

    // Filtra apenas Resolvidas
    fireEvent.click(btnResolvidas);
    expect(btnResolvidas).toHaveAttribute('aria-pressed', 'true');
    expect(within(secao).queryByText('Corretora Alfa · EX-0001')).toBeNull();
    expect(within(secao).getByText('Corretora Beta · EX-0002')).toBeInTheDocument();
    expect(within(secao).getByText('Nada agora. O pedido já avançou depois.')).toBeInTheDocument();

    // Abre diagnóstico da IA sem expor código técnico
    fireEvent.click(within(secao).getByRole('button', { name: 'Diagnóstico' }));
    const diag = await screen.findByRole('dialog');
    expect(await within(diag).findByText('O botão Próximo mudou de seletor.')).toBeInTheDocument();
    expect(diag).toHaveTextContent(
      'Provável: botão «Enviar». Confira no portal antes de clicar: pode enviar a proposta.',
    );
    expect(within(diag).queryByText('banco_nao_encontrado')).toBeNull();
  });

  it('pausar e voltar a ligar funcionam para gestor e não aparecem para administrativo', async () => {
    api.montar('gestor', '/robos/excelsior');

    const btnPausar = await screen.findByRole('button', { name: 'Pausar disparo' });
    fireEvent.click(btnPausar);

    const dialogo = await screen.findByRole('dialog', { name: 'Pausar disparo de Excelsior' });
    const campo = within(dialogo).getByLabelText(/Motivo da pausa/i);
    const confirmar = within(dialogo).getByRole('button', { name: 'Confirmar pausa' });
    expect(confirmar).toBeDisabled();

    // Menos de 3 caracteres mantém desabilitado
    fireEvent.change(campo, { target: { value: 'oi' } });
    expect(confirmar).toBeDisabled();

    fireEvent.change(campo, {
      target: { value: 'Portal da seguradora em manutenção até amanhã.' },
    });
    expect(confirmar).toBeEnabled();
    fireEvent.click(confirmar);

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(
      await screen.findByText(/Portal da seguradora em manutenção até amanhã\./),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Disparar' })).toBeDisabled();

    // Voltar a ligar envia { motivo: null }
    const btnReligar = await screen.findByRole('button', { name: 'Voltar a ligar' });
    fireEvent.click(btnReligar);

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Pausar disparo' })).toBeInTheDocument(),
    );
    expect(screen.getByRole('button', { name: 'Disparar' })).toBeEnabled();
  });

  it('administrativo não vê botão de pausar/voltar a ligar nem seletores propostos pela IA', async () => {
    mudar('excelsior', { pausado_motivo: 'Pausado pela gestão.' });
    api.rodadas.excelsior = [rodada({ prints: 0 })];

    api.montar('administrativo', '/robos/excelsior');
    const resumo = await screen.findByRole('article', { name: 'Excelsior' });
    expect(within(resumo).getByText(/Pausado pela gestão\./)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Pausar disparo|Voltar a ligar/i })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Seletores propostos pela IA' })).toBeNull();
    expect(api.total('/robos/seletores-propostos')).toBe(0);
  });

  it('gestor vê os seletores propostos pela IA recolhidos na página do robô', async () => {
    api.montar('gestor', '/robos/excelsior');
    const titulo = await screen.findByRole('heading', { name: 'Seletores propostos pela IA' });
    const details = titulo.closest('details')!;
    expect(details.open).toBe(false);
    details.open = true;
    fireEvent(details, new Event('toggle'));
    expect(await within(details).findByText('#btnAvancar')).toBeInTheDocument();
  });

  it('mostra e busca prints apenas nas 3 últimas rodadas e navega no lightbox pelo teclado', async () => {
    api.montar('gestor', '/robos/excelsior');

    const secaoRodadas = await screen.findByRole('region', { name: 'Histórico das rodadas' });
    const cartoesRodadas = within(secaoRodadas).getAllByRole('article');
    expect(cartoesRodadas).toHaveLength(4);

    // 1ª e 2ª rodadas buscaram prints; 3ª tem 0 prints; 4ª (r-4) NÃO busca prints mesmo tendo prints=2
    expect(await within(cartoesRodadas[0]!).findByRole('button', { name: 'Ampliar print 1 de 2' })).toBeInTheDocument();
    expect(await within(cartoesRodadas[1]!).findByRole('button', { name: 'Ampliar print 1 de 1' })).toBeInTheDocument();
    expect(within(cartoesRodadas[2]!).getByText('Sem print nesta rodada.')).toBeInTheDocument();
    expect(
      within(cartoesRodadas[3]!).getByText('Print guardado somente nas 3 últimas rodadas.'),
    ).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/rodadas/r-4/prints/'))).toBe(false);

    // Abre lightbox e navega com setas e Esc
    fireEvent.click(within(cartoesRodadas[0]!).getByRole('button', { name: 'Ampliar print 1 de 2' }));
    const lightbox = await screen.findByRole('dialog');
    expect(within(lightbox).getByRole('heading', { name: 'Print 1 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(await within(lightbox).findByRole('heading', { name: 'Print 2 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(await within(lightbox).findByRole('heading', { name: 'Print 1 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('abre o PainelDisparo e o pipeline a partir do cartão na página do robô', async () => {
    api.montar('gestor', '/robos/excelsior');
    const resumo = await screen.findByRole('article', { name: 'Excelsior' });

    fireEvent.click(within(resumo).getByRole('button', { name: 'Disparar' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Excelsior' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    await waitFor(() =>
      expect(api.disparos()).toEqual([{ robo: 'excelsior', parIds: ['p-1'] }]),
    );
    fireEvent.click(await within(janela).findByRole('button', { name: 'Fechar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    fireEvent.click(within(resumo).getByRole('link', { name: /2\s*Falta dado ou documento/i }));
    expect(await screen.findByText('EX-0002')).toBeInTheDocument();
    expect(window.location.search).toBe('?robo=excelsior&etapa=falta_dado');
  });

  it('rotinas mantêm o Disparar sem corpo só para gestor e sem botão de pausa nem consulta à fila', async () => {
    api.montar('gestor', '/robos/canario');
    const btnDisparar = await screen.findByRole('button', { name: 'Disparar' });
    expect(btnDisparar).toBeEnabled();
    expect(screen.queryByRole('button', { name: /Pausar disparo/i })).toBeNull();
    expect(api.total('/robos/canario/fila')).toBe(0);

    fireEvent.click(btnDisparar);
    await waitFor(() =>
      expect(api.disparos()).toEqual([{ robo: 'canario', parIds: null }]),
    );
  });

  it('rotinas bloqueiam Disparar para administrativo e para cópia de segurança', async () => {
    api.montar('administrativo', '/robos/canario');
    const btnAdmin = await screen.findByRole('button', { name: 'Disparar' });
    expect(btnAdmin).toBeDisabled();
    expect(btnAdmin).toHaveAccessibleDescription('Só o gestor dispara as rotinas.');
  });

  it('cópia de segurança explica que só roda de madrugada', async () => {
    api.montar('gestor', '/robos/backup');
    const btnBackup = await screen.findByRole('button', { name: 'Disparar' });
    expect(btnBackup).toBeDisabled();
    expect(btnBackup).toHaveAccessibleDescription('Só roda de madrugada, fora do expediente.');
  });

  it('mostra erro isolado em cada bloco com Tentar de novo; robô inexistente protegido', async () => {
    api.falhas = {
      '/robos': 500,
      '/robos/excelsior/rodadas': 500,
      '/robos/erros': 500,
    };
    api.montar('gestor', '/robos/excelsior');

    expect(
      await screen.findByText('Não foi possível carregar o estado deste robô.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Não foi possível carregar as rodadas.')).toBeInTheDocument();
    expect(
      await screen.findByText('Não foi possível carregar as falhas de 30 dias.'),
    ).toBeInTheDocument();

    api.falhas = {};
    fireEvent.click(screen.getAllByRole('button', { name: 'Tentar de novo' })[0]!);
    expect(await screen.findByRole('article', { name: 'Excelsior' })).toBeInTheDocument();
  });

  it('robô desconhecido não consulta /robos', async () => {
    api.montar('gestor', '/robos/inexistente');
    expect(await screen.findByRole('heading', { name: 'Robô não encontrado' })).toBeInTheDocument();
    expect(api.chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('comercial vê só o histórico com prints, sem estado, fila nem disparo', async () => {
    api.montar('comercial', '/robos/excelsior');
    expect(
      await screen.findByRole('button', { name: 'Ampliar print 1 de 2' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Disparar|Pausar/ })).toBeNull();
    expect(api.total('/robos')).toBe(0);
    expect(api.total('/robos/excelsior/fila')).toBe(0);
  });
});
