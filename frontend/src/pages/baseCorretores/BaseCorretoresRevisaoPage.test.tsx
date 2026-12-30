import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const FILA_MOCK = {
  abas: {
    match_nome: 2,
    sem_cnpj: 1,
  },
  itens: [
    {
      id: 101,
      tipo: 'match_nome',
      corretor_id: null,
      corretor_nome: null,
      resumo: 'seguradora: mapfre; nome: ALPHA CORR SEG',
      candidato: {
        corretor_id: '11111111-1111-4111-8111-111111111111',
        nome: 'ALPHA CORRETORA DE SEGUROS LTDA',
        score: 96.4,
      },
      pre_aprovado: true,
    },
    {
      id: 102,
      tipo: 'sem_cnpj',
      corretor_id: null,
      corretor_nome: null,
      resumo: 'linha 45; nome: CORRETORA SEM DOC',
      candidato: null,
      pre_aprovado: false,
    },
  ],
  total: 3,
};

describe('BaseCorretoresRevisaoPage (/base-corretores/revisao)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('desfazer de corretor anonimizado mostra a mensagem da spec 011b', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u-g', nome: 'Gestora', email: 'g@exemplo.test', papel: 'gestor' });
      }
      if (url.includes('/revisao/101/decisao') && method === 'POST') {
        return jsonResponse({ id: 101, decisao: 'aprovar' });
      }
      if (url.includes('/revisao/101/desfazer') && method === 'POST') {
        return jsonResponse({ detail: 'corretor_anonimizado' }, 409);
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    // 1º teste do arquivo: a 1ª montagem do App é fria (~0,5 s sob carga); esperar o pedido da fila sem varrer o DOM
    // não disputa a thread com essa montagem nem gasta nela o 1 s do findBy
    await waitFor(() => expect(fetchSpy.mock.calls.some(([u]) => String(u).includes('/base-corretores/revisao'))).toBe(true));
    const row101 = (await screen.findByText('#101')).closest('tr')!;
    expect(await screen.findByRole('button', { name: /Todos\s*3/i })).toBeInTheDocument();
    fireEvent.click(within(row101).getByRole('button', { name: 'Aprovar' }));

    const toast = await screen.findByRole('status');
    expect(toast).toHaveTextContent(/até 90 dias/i);
    expect(within(row101).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    const desfazerBtn = within(toast).getByRole('button', { name: 'Desfazer' });
    fireEvent.click(desfazerBtn);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Corretor anonimizado: a decisão não pode ser desfeita.');
    expect(alert).toHaveAttribute('aria-live', 'assertive');
    expect(screen.queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
  });

  it('oferece desfazer só no aviso com prazo de 90 dias, acessível por teclado, e reabre o item ao receber 200', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    let revisaoCalls = 0;
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u-g', nome: 'Gestora', email: 'g@exemplo.test', papel: 'gestor' });
      }
      if (url.includes('/revisao/101/decisao') && method === 'POST') {
        return jsonResponse({ id: 101, decisao: 'aprovar', pedidos_concluidos: 2, pedidos_com_robo: 1 });
      }
      if (url.includes('/revisao/102/decisao') && method === 'POST') {
        return jsonResponse({ id: 102, decisao: 'ignorar' });
      }
      if (url.includes('/revisao/102/desfazer') && method === 'POST') {
        return jsonResponse({ id: 102, desfeito: true }, 200);
      }
      if (url.includes('/base-corretores/revisao')) {
        revisaoCalls += 1;
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByRole('button', { name: /Todos\s*3/i });

    // Decide #101 -> botão Desfazer aparece só no toast com aria-live, prazo e foco automático
    const row101 = screen.getByText('#101').closest('tr')!;
    fireEvent.click(within(row101).getByRole('button', { name: 'Aprovar' }));

    const toast101 = await screen.findByRole('status');
    expect(toast101).toHaveAttribute('aria-live', 'polite');
    expect(toast101).toHaveAttribute('aria-atomic', 'true');
    expect(toast101).toHaveTextContent(/Item #101: aprovado com sucesso\./i);
    expect(toast101).toHaveTextContent(
      '2 pedidos de cadastro concluídos. 1 pedido continua aberto: robô em andamento.',
    );
    expect(toast101).toHaveTextContent(/até 90 dias, mas isso não reabre pedido concluído\./i);
    expect(within(row101).getByText('Aprovado')).toBeInTheDocument();
    expect(within(row101).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    const desfazer101 = within(toast101).getByRole('button', { name: 'Desfazer' });
    await waitFor(() => {
      expect(desfazer101).toHaveFocus();
    });
    expect(desfazer101).toHaveAccessibleDescription(/até 90 dias/i);

    // Tecla Escape fecha o aviso pelo teclado
    fireEvent.keyDown(desfazer101, { key: 'Escape' });
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    // Decide #102 -> foco vai para o Desfazer do novo aviso; ativar envia POST /desfazer (200)
    const row102 = screen.getByText('#102').closest('tr')!;
    fireEvent.click(within(row102).getByRole('button', { name: 'Ignorar' }));

    const toast102 = await screen.findByRole('status');
    expect(toast102).toHaveTextContent(/Item #102: ignorado com sucesso\./i);
    expect(toast102).toHaveTextContent(/até 90 dias\./i);
    expect(toast102).not.toHaveTextContent(/não reabre/i);
    expect(within(row102).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    const desfazer102 = within(toast102).getByRole('button', { name: 'Desfazer' });
    await waitFor(() => {
      expect(desfazer102).toHaveFocus();
    });

    fireEvent.click(document.activeElement!);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/102/desfazer',
        expect.objectContaining({ method: 'POST' }),
      );
    });

    const toastDesfeito = await waitFor(() => {
      const status = screen
        .getAllByRole('status')
        .find((el) => el.textContent?.includes('Decisão do item #102 desfeita.'));
      expect(status).toBeDefined();
      return status!;
    });
    expect(toastDesfeito).toHaveTextContent('Decisão do item #102 desfeita.');
    await waitFor(() => {
      expect(toastDesfeito).toHaveFocus();
    });
    expect(within(toastDesfeito).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    // Fila recarregada com botões de decisão restaurados no item #102
    await waitFor(() => {
      expect(revisaoCalls).toBeGreaterThanOrEqual(2);
    });
    const row102Reaberta = (await screen.findByText('#102')).closest('tr')!;
    expect(within(row102Reaberta).getByRole('button', { name: 'Ignorar' })).toBeInTheDocument();
  });

  it('mostra botões de decisão, filtros por tipo, aprovar pré-aprovados e desfazer apenas para gestor', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.includes('/base-corretores/revisao/101/decisao') && method === 'POST') {
        return jsonResponse({ id: 101, decisao: 'aprovar' });
      }
      if (url.includes('/base-corretores/revisao/101/desfazer') && method === 'POST') {
        return jsonResponse({ detail: 'decisao_final' }, 409);
      }
      if (
        url.includes('/base-corretores/revisao/pre-aprovados/aprovar') &&
        method === 'POST'
      ) {
        return jsonResponse({ aplicados: 1, erros: [] });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Fila de revisão' }),
    ).toBeInTheDocument();

    // Filtros por tipo (aguarda carregamento da fila)
    expect(await screen.findByRole('button', { name: /Todos\s*3/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Match por nome\s*2/i })).toBeInTheDocument();
    const semCnpjFiltro = screen.getByRole('button', { name: /Sem CNPJ\s*1/i });
    expect(semCnpjFiltro).toBeInTheDocument();

    // Item 101 com candidato, score e botões de decisão
    const row101 = screen.getByText('#101').closest('tr')!;
    expect(
      within(row101).getByText('ALPHA CORRETORA DE SEGUROS LTDA'),
    ).toBeInTheDocument();
    expect(within(row101).getByText('96%')).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Aprovar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Trocar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Nova' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Ignorar' })).toBeInTheDocument();

    // Aprovar item 101 -> exibe Desfazer apenas no toast (não na linha)
    fireEvent.click(within(row101).getByRole('button', { name: 'Aprovar' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/101/decisao',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ acao: 'aprovar' }),
        }),
      );
    });

    const toast = await screen.findByRole('status');
    expect(toast).toHaveTextContent(/até 90 dias/i);
    expect(within(row101).getByText('Aprovado')).toBeInTheDocument();
    expect(within(row101).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();

    const desfazerBtn = within(toast).getByRole('button', { name: 'Desfazer' });
    fireEvent.click(desfazerBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Esta decisão é final e não pode ser desfeita.',
    );

    // Botão de lote "Aprovar todos os pré-aprovados" abre confirmação antes de enviar
    const batchBtn = screen.getByRole('button', { name: /Aprovar todos os pré-aprovados/i });
    fireEvent.click(batchBtn);

    const confirmDialog = await screen.findByRole('dialog');
    expect(confirmDialog).toHaveTextContent('Aprovar todos os pré-aprovados?');
    expect(fetchSpy).not.toHaveBeenCalledWith(
      'http://localhost:8000/base-corretores/revisao/pre-aprovados/aprovar',
      expect.anything(),
    );

    fireEvent.click(within(confirmDialog).getByRole('button', { name: 'Confirmar aprovação' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/pre-aprovados/aprovar',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    expect(
      await screen.findByText(/1 item pré-aprovado confirmado/i),
    ).toBeInTheDocument();

    // Filtrar por aba Sem CNPJ
    fireEvent.click(semCnpjFiltro);
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\/revisao\?.*tipo=sem_cnpj/),
        expect.anything(),
      );
    });
  });

  it('exibe modo somente leitura sem botões de decisão para usuário comercial', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-com',
          nome: 'Carlos Comercial',
          email: 'carlos@exemplo.test',
          papel: 'comercial',
        });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText(/Modo somente leitura — apenas gestores podem decidir/i),
    ).toBeInTheDocument();
    expect(await screen.findByText('#101')).toBeInTheDocument();

    expect(
      screen.queryByRole('button', { name: /Aprovar todos os pré-aprovados/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprovar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Trocar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Nova' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ignorar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
  });

  it('exibe modo somente leitura sem botões quando API responde 403 para administrativo', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-adm',
          nome: 'Beatriz Admin',
          email: 'bia@exemplo.test',
          papel: 'administrativo',
        });
      }
      if (url.includes('/base-corretores/revisao')) {
        return new Response(null, { status: 403 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText(/Modo somente leitura — apenas gestores podem decidir/i),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', { name: 'Visualização restrita à gestão' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprovar' })).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Aprovar todos os pré-aprovados/i }),
    ).not.toBeInTheDocument();
  });

  it('mantém pendência por item em decisões paralelas sem liberar o outro item', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    let resolve101: ((res: Response) => void) | null = null;
    let resolve102: ((res: Response) => void) | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(
          jsonResponse({
            id: 'u-gestor',
            nome: 'Ana Gestora',
            email: 'ana@exemplo.test',
            papel: 'gestor',
          }),
        );
      }
      if (url.includes('/base-corretores/revisao/101/decisao') && method === 'POST') {
        return new Promise<Response>((resolve) => {
          resolve101 = resolve;
        });
      }
      if (url.includes('/base-corretores/revisao/102/decisao') && method === 'POST') {
        return new Promise<Response>((resolve) => {
          resolve102 = resolve;
        });
      }
      if (url.includes('/base-corretores/revisao')) {
        return Promise.resolve(jsonResponse(FILA_MOCK));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    });

    render(<App />);
    expect(await screen.findByText('#101')).toBeInTheDocument();

    const row101 = screen.getByText('#101').closest('tr')!;
    const row102 = screen.getByText('#102').closest('tr')!;

    // Inicia decisão no item #101 -> só #101 fica ocupado
    fireEvent.click(within(row101).getByRole('button', { name: 'Aprovar' }));
    await waitFor(() => {
      expect(within(row101).getByRole('button', { name: 'Aprovar' })).toBeDisabled();
    });
    expect(within(row102).getByRole('button', { name: 'Ignorar' })).not.toBeDisabled();

    // Inicia decisão em paralelo no item #102 -> ambos permanecem ocupados (#102 não libera #101)
    fireEvent.click(within(row102).getByRole('button', { name: 'Ignorar' }));
    await waitFor(() => {
      expect(within(row102).getByRole('button', { name: 'Ignorar' })).toBeDisabled();
    });
    expect(within(row101).getByRole('button', { name: 'Aprovar' })).toBeDisabled();

    // Conclui #101 -> #101 finaliza, mas #102 continua ocupado (#101 não libera #102)
    expect(resolve101).not.toBeNull();
    resolve101!(jsonResponse({ id: 101, decisao: 'aprovar' }));

    expect(await within(row101).findByText('Aprovado')).toBeInTheDocument();
    expect(within(row101).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Desfazer' })).not.toBeDisabled();
    expect(within(row102).getByRole('button', { name: 'Ignorar' })).toBeDisabled();
    expect(within(row102).getByRole('button', { name: 'Aprovar' })).toBeDisabled();

    // Conclui #102 -> agora #102 finaliza
    expect(resolve102).not.toBeNull();
    resolve102!(jsonResponse({ id: 102, decisao: 'ignorar' }));

    expect(await within(row102).findByText('Ignorado')).toBeInTheDocument();
    expect(within(row102).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Desfazer' })).not.toBeDisabled();
  });

  it('permite operar o seletor listbox do modal Trocar por teclado (setas, Enter e Esc)', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const CORRETORES_BUSCA = {
      itens: [
        {
          id: '11111111-1111-4111-8111-111111111111',
          tipo: 'pj',
          nome: 'ALPHA CORRETORA LTDA',
          documento: '11.444.777/0001-61',
          etapa: 'ativo',
          responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
        },
        {
          id: '22222222-2222-4222-8222-222222222222',
          tipo: 'pj',
          nome: 'BETA CORRETORA LTDA',
          documento: '11.222.333/0001-81',
          etapa: 'ativo',
          responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
        },
        {
          id: '33333333-3333-4333-8333-333333333333',
          tipo: 'pj',
          nome: 'GAMA CORRETORA LTDA',
          documento: null,
          etapa: 'ativo',
          responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
        },
      ],
      total: 3,
      pagina: 1,
      por_pagina: 10,
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.includes('/corretores?')) {
        return jsonResponse(CORRETORES_BUSCA);
      }
      if (url.includes('/base-corretores/revisao/101/decisao') && method === 'POST') {
        return jsonResponse({ id: 101, decisao: 'trocar' });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const row101 = (await screen.findByText('#101')).closest('tr')!;

    // Abre modal Trocar e aguarda opções no listbox
    fireEvent.click(within(row101).getByRole('button', { name: 'Trocar' }));

    const listbox = await screen.findByRole('listbox', { name: 'Corretoras encontradas' });
    const optAlpha = await within(listbox).findByRole('option', { name: /ALPHA CORRETORA LTDA/i });
    const optBeta = within(listbox).getByRole('option', { name: /BETA CORRETORA LTDA/i });
    const optGama = within(listbox).getByRole('option', { name: /GAMA CORRETORA LTDA/i });

    // Navega com setas a partir do campo de busca e no listbox
    const buscaInput = screen.getByLabelText('Buscar corretora na base');
    fireEvent.keyDown(buscaInput, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(optAlpha);

    fireEvent.keyDown(optAlpha, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(optBeta);

    fireEvent.keyDown(optBeta, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(optGama);

    fireEvent.keyDown(optGama, { key: 'ArrowUp' });
    expect(document.activeElement).toBe(optBeta);

    // Enter seleciona a opção focada
    fireEvent.keyDown(optBeta, { key: 'Enter' });
    expect(optBeta).toHaveAttribute('aria-selected', 'true');
    expect(optAlpha).toHaveAttribute('aria-selected', 'false');

    // Esc fecha o modal sem enviar decisão
    fireEvent.keyDown(optBeta, { key: 'Escape' });
    expect(
      screen.queryByRole('listbox', { name: 'Corretoras encontradas' }),
    ).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining('/base-corretores/revisao/101/decisao'),
      expect.anything(),
    );

    // Reabre, seleciona BETA por teclado (setas + Enter) e confirma a troca
    fireEvent.click(within(row101).getByRole('button', { name: 'Trocar' }));
    const listbox2 = await screen.findByRole('listbox', { name: 'Corretoras encontradas' });
    await within(listbox2).findByRole('option', { name: /BETA CORRETORA LTDA/i });

    fireEvent.keyDown(listbox2, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox2, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox2, { key: 'Enter' });

    fireEvent.click(screen.getByRole('button', { name: 'Confirmar troca' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/101/decisao',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            acao: 'trocar',
            corretor_id: '22222222-2222-4222-8222-222222222222',
          }),
        }),
      );
    });
  });

  it('mostra ações próprias para Nova no portal e Saiu do portal (spec 043)', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');
    const fila = {
      abas: { novo_no_portal: 1, saiu_do_portal: 1 },
      itens: [
        {
          id: 301,
          tipo: 'novo_no_portal',
          corretor_id: null,
          corretor_nome: null,
          resumo: 'seguradora: Ezze; codigo: E9; documento: **.***.***/****-55',
          candidato: null,
          pre_aprovado: false,
        },
        {
          id: 302,
          tipo: 'saiu_do_portal',
          corretor_id: '55555555-5555-4555-8555-555555555555',
          corretor_nome: 'OMICRON FICTICIA',
          resumo: 'seguradora: Suhai; codigo: S1; desde: 2026-12-01',
          candidato: null,
          pre_aprovado: false,
        },
      ],
      total: 2,
    };
    const corpos: unknown[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u', nome: 'Ana', email: 'ana@exemplo.test', papel: 'gestor' });
      }
      if (url.includes('/revisao/301/decisao')) {
        corpos.push(JSON.parse(String(init?.body)));
        return jsonResponse({ id: 301, decisao: 'nova' });
      }
      if (url.includes('/base-corretores/revisao')) return jsonResponse(fila);
      return jsonResponse([]);
    });
    render(<App />);
    const nova = (await screen.findAllByText('Nova no portal')).at(-1)!.closest('tr')!;
    const saiu = screen.getAllByText('Saiu do portal').at(-1)!.closest('tr')!;
    for (const nome of ['Criar cadastro', 'Ligar a existente', 'Descartar']) {
      expect(within(nova).getByRole('button', { name: nome })).toBeInTheDocument();
    }
    expect(within(nova).queryByRole('button', { name: 'Aprovar' })).toBeNull();
    for (const nome of ['Marcar sem cadastro', 'Manter']) {
      expect(within(saiu).getByRole('button', { name: nome })).toBeInTheDocument();
    }
    expect(within(saiu).queryByRole('button', { name: 'Nova' })).toBeNull();
    fireEvent.click(within(nova).getByRole('button', { name: 'Criar cadastro' }));
    await waitFor(() => expect(corpos).toEqual([{ acao: 'nova' }]));
  });

  it('envia o candidato exibido explicitamente ao aprovar match_nome sem pré-aprovação', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const candidatoId = '44444444-4444-4444-8444-444444444444';
    const filaMatchSemPre = {
      abas: { match_nome: 1 },
      itens: [
        {
          id: 205,
          tipo: 'match_nome',
          corretor_id: null,
          corretor_nome: null,
          resumo: 'seguradora: bradesco; nome: BETA CORR SEG',
          candidato: {
            corretor_id: candidatoId,
            nome: 'BETA CORRETORA DE SEGUROS LTDA',
            score: 86.5,
          },
          pre_aprovado: false,
        },
      ],
      total: 1,
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.includes('/base-corretores/revisao/205/decisao') && method === 'POST') {
        return jsonResponse({ id: 205, decisao: 'trocar' });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(filaMatchSemPre);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const row205 = (await screen.findByText('#205')).closest('tr')!;
    expect(within(row205).getByText('BETA CORRETORA DE SEGUROS LTDA')).toBeInTheDocument();

    fireEvent.click(within(row205).getByRole('button', { name: 'Aprovar' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/base-corretores/revisao/205/decisao',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            acao: 'trocar',
            corretor_id: candidatoId,
          }),
        }),
      );
    });

    expect(await within(row205).findByText('Aprovado')).toBeInTheDocument();
    expect(within(row205).queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument();
    const toast = await screen.findByRole('status');
    expect(toast).toHaveTextContent(/até 90 dias/i);
    expect(within(toast).getByRole('button', { name: 'Desfazer' })).toBeInTheDocument();
  });

  it('recarrega total e ajusta a paginação após decisões sem pular itens deslocados no offset', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const pendentes = Array.from({ length: 55 }, (_, idx) => {
      const id = idx + 1;
      return {
        id,
        tipo: 'sem_cnpj',
        corretor_id: null,
        corretor_nome: null,
        resumo: `linha ${id}; nome: CORRETORA ${id}`,
        candidato: null,
        pre_aprovado: false,
      };
    });

    const paginasSolicitadas: number[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }

      const decisaoMatch = /\/base-corretores\/revisao\/(\d+)\/decisao$/.exec(url);
      if (decisaoMatch && method === 'POST') {
        const id = Number(decisaoMatch[1]);
        const pos = pendentes.findIndex((it) => it.id === id);
        if (pos >= 0) {
          pendentes.splice(pos, 1);
        }
        return jsonResponse({ id, decisao: 'ignorar' });
      }

      if (url.includes('/base-corretores/revisao')) {
        const parsed = new URL(url);
        const pag = Number(parsed.searchParams.get('pagina') ?? '1');
        const porPagina = Number(parsed.searchParams.get('por_pagina') ?? '50');
        paginasSolicitadas.push(pag);
        const offset = (pag - 1) * porPagina;
        return jsonResponse({
          abas: { sem_cnpj: pendentes.length },
          itens: pendentes.slice(offset, offset + porPagina),
          total: pendentes.length,
        });
      }

      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('#1')).toBeInTheDocument();
    expect(screen.getByText('Mostrando 1–50 de 55')).toBeInTheDocument();
    expect(screen.getByText('Página 1 de 2')).toBeInTheDocument();

    // Resolve 6 itens na página 1 -> total cai para 49 e itens #51..#55 recuam para a página 1
    for (let id = 1; id <= 6; id += 1) {
      const row = screen.getByText(`#${id}`).closest('tr')!;
      fireEvent.click(within(row).getByRole('button', { name: 'Ignorar' }));
      expect(await within(row).findByText('Ignorado')).toBeInTheDocument();
    }

    // Próxima permanece disponível e recarrega a página 1 (não pula para página 2 vazia)
    const proximaBtn = screen.getByRole('button', { name: 'Próxima' });
    expect(proximaBtn).not.toBeDisabled();
    fireEvent.click(proximaBtn);

    expect(await screen.findByText('#51')).toBeInTheDocument();
    expect(screen.getByText('#55')).toBeInTheDocument();
    expect(screen.getByText('#7')).toBeInTheDocument();
    expect(screen.queryByText('#1')).not.toBeInTheDocument();
    expect(paginasSolicitadas).toEqual([1, 1]);
  });

  it('ajusta de volta para a página válida quando a página atual fica vazia após decisões', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const pendentes = Array.from({ length: 51 }, (_, idx) => {
      const id = idx + 1;
      return {
        id,
        tipo: 'sem_cnpj',
        corretor_id: null,
        corretor_nome: null,
        resumo: `linha ${id}; nome: CORRETORA ${id}`,
        candidato: null,
        pre_aprovado: false,
      };
    });

    const paginasSolicitadas: number[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }

      const decisaoMatch = /\/base-corretores\/revisao\/(\d+)\/decisao$/.exec(url);
      if (decisaoMatch && method === 'POST') {
        const id = Number(decisaoMatch[1]);
        const pos = pendentes.findIndex((it) => it.id === id);
        if (pos >= 0) {
          pendentes.splice(pos, 1);
        }
        return jsonResponse({ id, decisao: 'ignorar' });
      }

      if (url.includes('/base-corretores/revisao')) {
        const parsed = new URL(url);
        const pag = Number(parsed.searchParams.get('pagina') ?? '1');
        const porPagina = Number(parsed.searchParams.get('por_pagina') ?? '50');
        paginasSolicitadas.push(pag);
        const offset = (pag - 1) * porPagina;
        return jsonResponse({
          abas: { sem_cnpj: pendentes.length },
          itens: pendentes.slice(offset, offset + porPagina),
          total: pendentes.length,
        });
      }

      return new Response(null, { status: 404 });
    });

    render(<App />);

    // Avança sem decisões para a página 2 (item #51)
    expect(await screen.findByText('#1')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));

    const row51 = (await screen.findByText('#51')).closest('tr')!;
    expect(screen.getByText('Página 2 de 2')).toBeInTheDocument();

    // Resolve o único item da página 2 -> total cai para 50 (máx. 1 página)
    fireEvent.click(within(row51).getByRole('button', { name: 'Ignorar' }));
    expect(await within(row51).findByText('Ignorado')).toBeInTheDocument();

    expect(screen.getByText('Restam 50 pendentes')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();

    // Anterior volta para a página válida (1) e recarrega os 50 itens restantes
    fireEvent.click(screen.getByRole('button', { name: 'Anterior' }));
    expect(await screen.findByText('#1')).toBeInTheDocument();
    expect(screen.getByText('#50')).toBeInTheDocument();
    expect(paginasSolicitadas).toEqual([1, 2, 1]);
  });

  it('redireciona automaticamente para a última página válida se o backend devolver página além do total', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    const pendentes = Array.from({ length: 52 }, (_, idx) => {
      const id = idx + 1;
      return {
        id,
        tipo: 'sem_cnpj',
        corretor_id: null,
        corretor_nome: null,
        resumo: `linha ${id}; nome: CORRETORA ${id}`,
        candidato: null,
        pre_aprovado: false,
      };
    });

    const paginasSolicitadas: number[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();

      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-gestor',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }

      if (url.includes('/base-corretores/revisao')) {
        const parsed = new URL(url);
        const pag = Number(parsed.searchParams.get('pagina') ?? '1');
        const porPagina = Number(parsed.searchParams.get('por_pagina') ?? '50');
        paginasSolicitadas.push(pag);
        // Simula itens resolvidos externamente entre a carga da página 1 e o pedido da página 2
        if (pag === 2 && pendentes.length > 40) {
          pendentes.splice(40);
        }
        const offset = (pag - 1) * porPagina;
        return jsonResponse({
          abas: { sem_cnpj: pendentes.length },
          itens: pendentes.slice(offset, offset + porPagina),
          total: pendentes.length,
        });
      }

      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByText('#1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));

    // Página 2 voltou vazia com total=40 -> ajustou automaticamente para página 1
    expect(await screen.findByText('#40')).toBeInTheDocument();
    expect(screen.queryByText('#41')).not.toBeInTheDocument();
    expect(screen.queryByText('Mostrando 1–50 de 52')).not.toBeInTheDocument();
    expect(screen.queryByText('Nenhum item pendente')).not.toBeInTheDocument();
    expect(paginasSolicitadas).toEqual([1, 2, 1]);
  });

  it('usa layout em bloco móvel com rótulos e ações de decisão visíveis no celular', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u-g', nome: 'Gestora', email: 'g@exemplo.test', papel: 'gestor' });
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const tabela = await screen.findByRole('table');
    expect(tabela).toHaveClass('tabela-bloco-movel');
    const row101 = (await screen.findByText('#101')).closest('tr')!;
    const celulas = within(row101).getAllByRole('cell');
    expect(celulas.map((c) => c.getAttribute('data-rotulo'))).toEqual([
      'Item',
      'Origem / resumo',
      'Principal candidato',
      'Score',
      'Decisão',
    ]);
    expect(celulas[4]).toHaveClass('revisao-col-acoes', 'bloco-acoes');
    expect(within(row101).getByRole('button', { name: 'Aprovar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Trocar' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Nova' })).toBeInTheDocument();
    expect(within(row101).getByRole('button', { name: 'Ignorar' })).toBeInTheDocument();
  });

  it('cancela confirmação em lote de pré-aprovados sem chamar a API e oculta lista vazia em erro', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');

    let falhar = false;
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u-g', nome: 'Gestora', email: 'g@exemplo.test', papel: 'gestor' });
      }
      if (url.includes('/base-corretores/revisao')) {
        if (falhar) {
          return jsonResponse({ detail: 'erro' }, 500);
        }
        return jsonResponse(FILA_MOCK);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByText('#101')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Aprovar todos os pré-aprovados/i }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Cancelar' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining('/revisao/pre-aprovados/aprovar'),
      expect.anything(),
    );

    falhar = true;
    fireEvent.click(screen.getByRole('button', { name: /Match por nome/i }));
    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent('Não foi possível carregar a fila de revisão.');
    expect(screen.queryByText('Nenhum item pendente')).not.toBeInTheDocument();
  });

  it('clique duplo na confirmação do lote envia uma vez e o erro aparece', async () => {
    window.history.replaceState(null, '', '/base-corretores/revisao');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return jsonResponse({ id: 'u-g', nome: 'Gestora', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.includes('/pre-aprovados/aprovar')) return jsonResponse({}, 500);
      return jsonResponse(FILA_MOCK);
    });
    render(<App />);
    await screen.findByText('#101');
    fireEvent.click(screen.getByRole('button', { name: /Aprovar todos os pré-aprovados/i }));
    const confirmar = within(await screen.findByRole('dialog')).getByRole('button', { name: 'Confirmar aprovação' });
    fireEvent.click(confirmar);
    fireEvent.click(confirmar);
    expect(await screen.findByText('Não foi possível aprovar os pré-aprovados.')).toBeInTheDocument();
    expect(fetchSpy.mock.calls.filter(([u]) => String(u).includes('/pre-aprovados/aprovar'))).toHaveLength(1);
  });
});
