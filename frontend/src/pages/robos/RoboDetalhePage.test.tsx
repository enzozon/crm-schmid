import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { limparCatalogoEmMemoria, limparMotivosEmMemoria, type Rodada } from './api';

// Só dados fictícios.
type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const agora = Date.now();
const iso = (minAtras: number) => new Date(agora - minAtras * 60000).toISOString();

function criarRodada(extra: Partial<Rodada> = {}): Rodada {
  return {
    id: 'rodada-3',
    robo: 'excelsior',
    iniciada_em: iso(12),
    terminada_em: iso(10),
    duracao_s: 75,
    resultado: 'ok',
    resumo: '2 cadastros finalizados sem intercorrências.',
    motivo: null,
    motivo_info: null,
    detalhe: { pares: 2, erros: 0 },
    prints: 0,
    ...extra,
  };
}

let chamadas: string[];
let rodadasMock: Rodada[];
let rodadasStatus: number;
let motivosMock: Record<string, { titulo: string; explicacao: string; acao: string }>;
let printHandler: (robo: string, rodadaId: string, n: number) => Response;

function montarDetalhe(papel: Papel, robo = 'excelsior') {
  window.history.replaceState(null, '', `/robos/${robo}`);
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const metodo = init?.method ?? 'GET';
    chamadas.push(`${metodo} ${url}`);

    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Usuária Teste', email: 'teste@exemplo.com', papel });
    }
    if (url.endsWith('/robos')) {
      return json([
        {
          robo: 'excelsior',
          estado: 'no_ar',
          ultimo_batimento: iso(1),
          ultima_execucao: iso(10),
          proxima_execucao: iso(-15),
          taxa_7d: 92,
          taxa_30d: 95,
          ultimo_erro: null,
          acionavel: false,
          pedido_pendente: false,
          dias_sem_falha: 8,
          ultima_rodada: rodadasMock[0]
            ? { resultado: rodadasMock[0].resultado, terminada_em: rodadasMock[0].terminada_em }
            : null,
        },
      ]);
    }
    if (url.endsWith('/robos/motivos')) {
      return json(motivosMock);
    }
    const printMatch = /\/robos\/([^/]+)\/rodadas\/([^/]+)\/prints\/(\d+)$/.exec(url);
    if (printMatch?.[1] && printMatch[2] && printMatch[3]) {
      return printHandler(printMatch[1], printMatch[2], Number(printMatch[3]));
    }
    if (/\/robos\/[^/]+\/rodadas$/.test(url)) {
      if (rodadasStatus !== 200) return new Response(null, { status: rodadasStatus });
      return json(rodadasMock);
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
}

describe('Detalhe do robô (/robos/:robo)', () => {
  beforeEach(() => {
    limparCatalogoEmMemoria();
    limparMotivosEmMemoria();
    chamadas = [];
    rodadasStatus = 200;
    motivosMock = {
      captcha: {
        titulo: 'Bloqueio por captcha',
        explicacao: 'O portal pediu confirmação visual durante o envio.',
        acao: 'Aguarde a próxima janela ou execute o envio manual.',
      },
    };
    rodadasMock = [
      criarRodada({
        id: 'rodada-3',
        resultado: 'erro',
        resumo: 'Parou na etapa de envio por captcha.',
        motivo: 'captcha',
        motivo_info: motivosMock.captcha,
        detalhe: { pares: 1, erros: 1 },
        prints: 2,
      }),
      criarRodada({
        id: 'rodada-2',
        terminada_em: iso(60),
        resultado: 'parcial',
        resumo: '1 enviado e 1 aguardando revisão.',
        motivo: null,
        detalhe: { pares: 2 },
        prints: 0,
      }),
      criarRodada({
        id: 'rodada-1',
        terminada_em: iso(120),
        resultado: 'ok',
        resumo: '3 pares enviados com sucesso.',
        prints: 0,
      }),
    ];
    printHandler = () => new Response(new Blob(['png-ficticio'], { type: 'image/png' }), { status: 200 });
    vi.spyOn(URL, 'createObjectURL').mockImplementation(() => 'blob:http://localhost/print-fake');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    window.history.replaceState(null, '', '/');
  });

  it('destaca a última rodada, mostra bloco o que aconteceu / por quê / o que fazer, timeline e lightbox por teclado', async () => {
    montarDetalhe('gestor', 'excelsior');

    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(await screen.findByText('8 dias sem falha')).toBeInTheDocument();

    const destaque = screen.getByRole('region', { name: 'Última rodada' });
    expect(within(destaque).getByText('Falha')).toBeInTheDocument();
    expect(within(destaque).getByText('Parou na etapa de envio por captcha.')).toBeInTheDocument();
    expect(within(destaque).getByText('Bloqueio por captcha')).toBeInTheDocument();
    expect(within(destaque).getByText('O portal pediu confirmação visual durante o envio.')).toBeInTheDocument();
    expect(within(destaque).getByText('Aguarde a próxima janela ou execute o envio manual.')).toBeInTheDocument();

    const anteriores = screen.getByRole('region', { name: 'Rodadas anteriores' });
    expect(within(anteriores).getByText('1 enviado e 1 aguardando revisão.')).toBeInTheDocument();
    expect(within(anteriores).getByText('3 pares enviados com sucesso.')).toBeInTheDocument();

    // Abre o primeiro print no lightbox e navega com teclado (ArrowRight -> ArrowLeft -> Escape)
    const btnPrint1 = await within(destaque).findByRole('button', { name: 'Ampliar print 1 de 2' });
    fireEvent.click(btnPrint1);

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'Print 1 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(await within(dialog).findByRole('heading', { name: 'Print 2 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(await within(dialog).findByRole('heading', { name: 'Print 1 de 2' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('motivo desconhecido mostra o código cru e "sem explicação cadastrada"', async () => {
    rodadasMock = [
      criarRodada({
        id: 'rodada-unk',
        resultado: 'erro',
        resumo: 'Falha inesperada no portal.',
        motivo: 'codigo_desconhecido_xyz',
        motivo_info: null,
        prints: 0,
      }),
    ];
    montarDetalhe('gestor', 'excelsior');

    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    expect(within(destaque).getAllByText('codigo_desconhecido_xyz').length).toBeGreaterThan(0);
    expect(within(destaque).getByText('sem explicação cadastrada')).toBeInTheDocument();
    // prints=0 não deve mostrar galeria nem buscar prints
    expect(within(destaque).queryByRole('list', { name: 'Prints da rodada' })).toBeNull();
    expect(chamadas.some((c) => c.includes('/prints/'))).toBe(false);
  });

  it('mostra "print indisponível" quando a imagem retorna 404', async () => {
    rodadasMock = [
      criarRodada({
        id: 'rodada-404-print',
        resultado: 'ok',
        resumo: 'Execução concluída.',
        prints: 2,
      }),
    ];
    printHandler = (_robo, _id, n) =>
      n === 2
        ? new Response(null, { status: 404 })
        : new Response(new Blob(['png'], { type: 'image/png' }), { status: 200 });

    montarDetalhe('gestor', 'excelsior');

    const destaque = await screen.findByRole('region', { name: 'Última rodada' });
    expect(await within(destaque).findByRole('button', { name: 'Ampliar print 1 de 2' })).toBeInTheDocument();
    const alertaPrint = await within(destaque).findByRole('alert');
    expect(alertaPrint).toHaveTextContent('print indisponível');
  });

  it('mostra estado vazio quando ainda não há rodadas registradas', async () => {
    rodadasMock = [];
    montarDetalhe('administrativo', 'backup');

    expect(await screen.findByText('Ainda sem rodadas registradas')).toBeInTheDocument();
    expect(chamadas.some((c) => c.includes('/prints/'))).toBe(false);
  });

  it('mostra erro da API com botão "Tentar de novo" e trata 404 de robô desconhecido', async () => {
    rodadasStatus = 500;
    montarDetalhe('gestor', 'excelsior');

    expect(await screen.findByText(/Não foi possível carregar as rodadas/)).toBeInTheDocument();
    rodadasStatus = 200;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await screen.findByRole('region', { name: 'Última rodada' })).toBeInTheDocument();
  });

  it('mostra "Robô não encontrado" quando a API retorna 404', async () => {
    rodadasStatus = 404;
    montarDetalhe('gestor', 'inexistente');

    expect(await screen.findByRole('heading', { name: 'Robô não encontrado' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Voltar para Saúde dos robôs' })).toHaveAttribute('href', '/robos');
  });

  it('comercial vê acesso restrito e não consulta a API de robôs', async () => {
    montarDetalhe('comercial', 'excelsior');

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('refaz a consulta das rodadas automaticamente a cada 30 s', async () => {
    rodadasMock = [criarRodada({ prints: 0 })];
    vi.useFakeTimers();
    montarDetalhe('gestor', 'excelsior');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(chamadas.filter((c) => c.endsWith('/robos/excelsior/rodadas'))).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(chamadas.filter((c) => c.endsWith('/robos/excelsior/rodadas'))).toHaveLength(2);
  });
});
