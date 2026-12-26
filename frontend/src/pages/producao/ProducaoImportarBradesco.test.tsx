import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { ColetaBradesco } from '../../components/producao/coletasBradesco';
import { ADMIN_ME, COMERCIAL_ME, GESTOR_ME } from '../../test/fixtures/producaoFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const COLETA_CONCLUIDA: ColetaBradesco = {
  id: 'col-1',
  situacao: 'concluida',
  pedido_por_nome: null,
  criado_em: '2026-12-07T09:00:00Z',
  iniciado_em: '2026-12-07T09:00:05Z',
  concluido_em: '2026-12-07T09:02:10Z',
  resumo: {
    bi_xlsx: [
      {
        fonte: 'bi_xlsx',
        referencia: '2026-12-07',
        situacao: 'publicada',
        corretoras: 42,
        linhas: 120,
        parcelas: 0,
        pendencias: 3,
      },
    ],
    premio_aceito_xls: [
      {
        fonte: 'premio_aceito_xls',
        referencia: '2026-12-01',
        situacao: 'previa',
        corretoras: 15,
        linhas: 0,
        parcelas: 340,
        pendencias: 0,
      },
      {
        fonte: 'premio_aceito_xls',
        referencia: '2026-11-01',
        situacao: 'sem_novidade',
      },
    ],
    mapa_pdf: {
      fonte: 'mapa_pdf',
      referencia: '2026-12-06',
      situacao: 'erro',
    },
  },
};

function mockImportarFetch(options: {
  me?: unknown;
  ultima?: ColetaBradesco | null | (() => ColetaBradesco | null);
  onPostColeta?: (init?: RequestInit) => Response;
}) {
  const me = options.me ?? GESTOR_ME;
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method ?? 'GET').toUpperCase();

    if (url.endsWith('/auth/me')) return jsonResponse(me);
    if (url.includes('/corretores') && method === 'GET') {
      return jsonResponse({ itens: [], total: 0, por_etapa: {} });
    }
    if (url.endsWith('/producao/coletas/ultima') && method === 'GET') {
      const data = typeof options.ultima === 'function' ? options.ultima() : (options.ultima ?? null);
      return jsonResponse(data);
    }
    if (url.endsWith('/producao/coletas') && method === 'POST') {
      if (options.onPostColeta) {
        return options.onPostColeta(init);
      }
      return jsonResponse(
        {
          id: 'col-novo',
          situacao: 'pendente',
          pedido_por_nome: 'Ana Gestora',
          criado_em: '2026-12-07T10:00:00Z',
          iniciado_em: null,
          concluido_em: null,
          resumo: null,
        } satisfies ColetaBradesco,
        201,
      );
    }
    return new Response(null, { status: 404 });
  });
}

describe('Card Bradesco na tela Produção -> Importar (spec 016)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('renderiza última coleta concluída com resumo por fonte, referência dd/mm/aaaa e contagens', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ ultima: COLETA_CONCLUIDA });

    render(<App />);

    const heading = await screen.findByRole('heading', { name: 'Bradesco' });
    const card = heading.closest('section')!;
    const q = within(card);

    expect(await q.findByText('Concluída')).toBeInTheDocument();
    expect(q.getByText(/Agenda automática/)).toBeInTheDocument();
    expect(q.getByText(/Concluída em/)).toBeInTheDocument();

    // Referências em dd/mm/aaaa
    expect(q.getByText('07/12/2026')).toBeInTheDocument();
    expect(q.getByText('01/12/2026')).toBeInTheDocument();
    expect(q.getByText('01/11/2026')).toBeInTheDocument();
    expect(q.getByText('06/12/2026')).toBeInTheDocument();

    // Situações do resumo por fonte
    expect(q.getByText('Publicada')).toBeInTheDocument();
    expect(q.getByText('Prévia')).toBeInTheDocument();
    expect(q.getByText('Sem novidade')).toBeInTheDocument();
    expect(q.getByText('Erro')).toBeInTheDocument();

    // Contagens
    expect(q.getByText('42 corretoras')).toBeInTheDocument();
    expect(q.getByText('120 linhas')).toBeInTheDocument();
    expect(q.getByText('3 pendências')).toBeInTheDocument();
    expect(q.getByText('15 corretoras')).toBeInTheDocument();
    expect(q.getByText('340 parcelas')).toBeInTheDocument();

    const botao = q.getByRole('button', { name: 'Atualizar do Bradesco agora' });
    expect(botao).toBeEnabled();
  });

  it('avisa o Mapa pulado sem criar linha falsa na tabela', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ ultima: { ...COLETA_CONCLUIDA, resumo: { mapa: 'sem_dados' } } });

    render(<App />);

    const heading = await screen.findByRole('heading', { name: 'Bradesco' });
    const q = within(heading.closest('section')!);
    expect(await q.findByText(/Mapa de Produção estava sem dados/)).toBeInTheDocument();
    expect(q.queryByRole('table')).not.toBeInTheDocument();
  });

  it('avisa o Mapa com erro sem criar linha falsa e mantém as outras fontes', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ ultima: { ...COLETA_CONCLUIDA, resumo: { mapa: 'erro' } } });
    render(<App />);
    const heading = await screen.findByRole('heading', { name: 'Bradesco' });
    const q = within(heading.closest('section')!);
    expect(await q.findByText(/Mapa de Produção falhou/)).toBeInTheDocument();
    expect(q.queryByRole('table')).not.toBeInTheDocument();
  });

  it('mostra o aviso do Mapa junto das outras fontes', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({
      ultima: { ...COLETA_CONCLUIDA, resumo: { ...COLETA_CONCLUIDA.resumo, mapa: 'erro' } },
    });
    render(<App />);
    const heading = await screen.findByRole('heading', { name: 'Bradesco' });
    const q = within(heading.closest('section')!);
    expect(await q.findByText(/Mapa de Produção falhou/)).toBeInTheDocument();
    expect(q.getByRole('table')).toBeInTheDocument();
  });

  it('renderiza estado precisa_login com a orientação do Chrome do escritório', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({
      ultima: {
        id: 'col-login',
        situacao: 'precisa_login',
        pedido_por_nome: 'Ana Gestora',
        criado_em: '2026-12-07T09:00:00Z',
        iniciado_em: '2026-12-07T09:01:00Z',
        concluido_em: '2026-12-07T09:01:30Z',
        resumo: {},
      },
    });

    render(<App />);

    const heading = await screen.findByRole('heading', { name: 'Bradesco' });
    const card = heading.closest('section')!;
    const q = within(card);

    expect(await q.findByText('Precisa de login')).toBeInTheDocument();
    expect(
      q.getByText('Entre no portal Bradesco no Chrome do escritório'),
    ).toBeInTheDocument();
    expect(q.getByText(/Pedido por Ana Gestora/)).toBeInTheDocument();
    expect(q.getByRole('button', { name: 'Atualizar do Bradesco agora' })).toBeEnabled();
  });

  it.each([
    [{ manutencao_ate: '2026-12-27' }, 'Bradesco em manutenção até 27/12'],
    [{}, 'Bradesco em manutenção'],
  ])('mostra a manutenção em tom neutro, sem instrução de login (%j)', async (resumo, texto) => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ ultima: { ...COLETA_CONCLUIDA, situacao: 'manutencao', resumo } });
    render(<App />);
    expect(await screen.findByText(texto)).toBeInTheDocument();
    expect(screen.getByText('Em manutenção').closest('.badge')).toHaveClass('badge-neutral');
    expect(screen.queryByText(/Entre no portal/)).not.toBeInTheDocument();
    expect(screen.queryByText(/não foi concluída/)).not.toBeInTheDocument();
  });

  it('renderiza estados erro, sem coleta e desabilita o botão quando pendente ou rodando', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({
      ultima: {
        id: 'col-err',
        situacao: 'erro',
        pedido_por_nome: null,
        criado_em: '2026-12-07T09:00:00Z',
        iniciado_em: '2026-12-07T09:00:10Z',
        concluido_em: '2026-12-07T09:02:00Z',
        resumo: null,
      },
    });

    const { unmount } = render(<App />);
    const cardErro = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    expect(await within(cardErro).findByText('Erro')).toBeInTheDocument();
    expect(within(cardErro).getByRole('alert')).toBeInTheDocument();
    expect(
      within(cardErro).getByRole('button', { name: 'Atualizar do Bradesco agora' }),
    ).toBeEnabled();
    unmount();

    // Sem coleta registrada (null)
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ ultima: null });

    const rNull = render(<App />);
    const cardNull = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    expect(await within(cardNull).findByText(/Nenhuma coleta registrada ainda/i)).toBeInTheDocument();
    expect(
      within(cardNull).getByRole('button', { name: 'Atualizar do Bradesco agora' }),
    ).toBeEnabled();
    rNull.unmount();

    // Rodando -> botão desabilitado
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({
      ultima: {
        id: 'col-run',
        situacao: 'rodando',
        pedido_por_nome: 'Ana Gestora',
        criado_em: '2026-12-07T09:00:00Z',
        iniciado_em: '2026-12-07T09:00:10Z',
        concluido_em: null,
        resumo: null,
      },
    });

    render(<App />);
    const cardRun = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    expect(await within(cardRun).findByText('Em andamento')).toBeInTheDocument();
    expect(
      within(cardRun).getByRole('button', { name: 'Atualizar do Bradesco agora' }),
    ).toBeDisabled();
  });

  it('oculta o botão Atualizar do Bradesco agora para administrativo, mantendo a leitura da última coleta', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({ me: ADMIN_ME, ultima: COLETA_CONCLUIDA });

    render(<App />);

    const card = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    expect(await within(card).findByText('Concluída')).toBeInTheDocument();
    expect(
      within(card).queryByRole('button', { name: 'Atualizar do Bradesco agora' }),
    ).not.toBeInTheDocument();
  });

  it('gestor solicita coleta com sucesso (201) enviando X-Requested-With e desabilita o botão', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    let postHeaders: HeadersInit | undefined;

    mockImportarFetch({
      ultima: COLETA_CONCLUIDA,
      onPostColeta: (init) => {
        postHeaders = init?.headers;
        return jsonResponse(
          {
            id: 'col-201',
            situacao: 'pendente',
            pedido_por_nome: 'Ana Gestora',
            criado_em: '2026-12-07T10:05:00Z',
            iniciado_em: null,
            concluido_em: null,
            resumo: null,
          } satisfies ColetaBradesco,
          201,
        );
      },
    });

    render(<App />);

    const card = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    const q = within(card);
    await q.findByText('Concluída');

    const botao = q.getByRole('button', { name: 'Atualizar do Bradesco agora' });
    fireEvent.click(botao);

    expect(await q.findByText('Pendente')).toBeInTheDocument();
    expect(q.getByRole('button', { name: 'Atualizar do Bradesco agora' })).toBeDisabled();
    expect(postHeaders).toEqual(expect.objectContaining({ 'X-Requested-With': 'crm' }));
    expect(q.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('trata 409 no POST /producao/coletas como já pedido sem erro e exibe a coleta ativa', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    mockImportarFetch({
      ultima: COLETA_CONCLUIDA,
      onPostColeta: () =>
        jsonResponse(
          {
            id: 'col-ativo-409',
            situacao: 'rodando',
            pedido_por_nome: 'Outro Gestor',
            criado_em: '2026-12-07T10:00:00Z',
            iniciado_em: '2026-12-07T10:01:00Z',
            concluido_em: null,
            resumo: null,
          } satisfies ColetaBradesco,
          409,
        ),
    });

    render(<App />);

    const card = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    const q = within(card);
    await q.findByText('Concluída');

    fireEvent.click(q.getByRole('button', { name: 'Atualizar do Bradesco agora' }));

    expect(await q.findByText('Em andamento')).toBeInTheDocument();
    expect(q.getByText(/já foi solicitada/i)).toBeInTheDocument();
    expect(q.getByText(/Pedido por Outro Gestor/)).toBeInTheDocument();
    expect(q.getByRole('button', { name: 'Atualizar do Bradesco agora' })).toBeDisabled();
    expect(q.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('recarrega a última coleta a cada 15 s enquanto pendente/rodando e para ao concluir', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    window.history.replaceState(null, '', '/producao/bradesco/importar');

    let ultimaCalls = 0;
    mockImportarFetch({
      ultima: () => {
        ultimaCalls += 1;
        if (ultimaCalls === 1) {
          return {
            id: 'col-poll',
            situacao: 'pendente',
            pedido_por_nome: 'Ana Gestora',
            criado_em: '2026-12-07T10:00:00Z',
            iniciado_em: null,
            concluido_em: null,
            resumo: null,
          };
        }
        if (ultimaCalls === 2) {
          return {
            id: 'col-poll',
            situacao: 'rodando',
            pedido_por_nome: 'Ana Gestora',
            criado_em: '2026-12-07T10:00:00Z',
            iniciado_em: '2026-12-07T10:00:10Z',
            concluido_em: null,
            resumo: null,
          };
        }
        return COLETA_CONCLUIDA;
      },
    });

    render(<App />);

    const card = (await screen.findByRole('heading', { name: 'Bradesco' })).closest('section')!;
    const q = within(card);
    expect(await q.findByText('Pendente')).toBeInTheDocument();
    expect(ultimaCalls).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    await waitFor(() => {
      expect(q.getByText('Em andamento')).toBeInTheDocument();
    });
    expect(ultimaCalls).toBe(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    await waitFor(() => {
      expect(q.getByText('Concluída')).toBeInTheDocument();
    });
    expect(ultimaCalls).toBe(3);

    // Não faz mais polling após concluir
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(ultimaCalls).toBe(3);
  });

  it('comercial não consulta /producao/coletas/ultima ao acessar /producao/importar', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    const spy = mockImportarFetch({ me: COMERCIAL_ME, ultima: COLETA_CONCLUIDA });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      spy.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/coletas'),
      ),
    ).toBe(false);
  });
});
