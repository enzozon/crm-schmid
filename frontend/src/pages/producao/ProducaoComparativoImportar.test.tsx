import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import * as echarts from 'echarts/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import {
  ADMIN_ME,
  COMERCIAL_ME,
  COMPARATIVO_FIXTURE,
  GESTOR_ME,
  HISTORICO_FIXTURE,
  PREVIA_BI_COM_SUBSTITUI_FIXTURE,
  PREVIA_BI_SEM_REF_FIXTURE,
  PREVIA_DIVERGENTE_FIXTURE,
  REFERENCIAS_ATIVAS,
} from '../../test/fixtures/producaoFixtures';

type ListaItem = (typeof HISTORICO_FIXTURE.itens)[number];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Comparativo, Importar e Histórico (permissões e fluxos)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('Comparativo ano cheio com base de BI de 30/12 mostra a data de corte (spec 007)', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) {
        const anoCheio = url.includes('modo=ano_cheio');
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          permite_ano_cheio: true,
          ...(anoCheio
            ? { modo: 'ano_cheio', base_fonte: 'ano_cheio', base_referencia: '2025-12-30' }
            : {}),
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const botao = await screen.findByRole('button', { name: '2025 ano cheio' });
    await waitFor(() => expect(botao).toBeEnabled());
    fireEvent.click(botao);
    expect(
      (await screen.findAllByText(/2025 ano cheio · BI até 30\/12\/2025/)).length,
    ).toBeGreaterThan(0);
  });

  it('Comparativo exibe modo proporcional/ano cheio, base estimada (*), base indisponível (—) e trata 409', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) return jsonResponse(COMPARATIVO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Comparativo 2025 × 2026' },
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('*')).toBeInTheDocument();
    expect(screen.getByText('Base indisponível')).toBeInTheDocument();

    // Troca para ano cheio
    fireEvent.click(screen.getByRole('button', { name: '2025 ano cheio' }));
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('modo=ano_cheio'))).toBe(true);
    });
    unmount();

    // 409 base ausente -> estado vazio
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) {
        return jsonResponse({ detail: 'Base do ano anterior ausente' }, 409);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByRole(
        'heading',
        { name: 'Falta a base do ano anterior' },
      ),
    ).toBeInTheDocument();
    // Comercial não vê botão Importar
    expect(screen.queryByRole('link', { name: /Importar/i })).not.toBeInTheDocument();
  });

  it('cartão mostra o total do grupo com a % oficial, rotula estimativa e o seletor envia a referência', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    const urls: URL[] = [];
    const referencias = {
      ...REFERENCIAS_ATIVAS,
      bi: [
        ...REFERENCIAS_ATIVAS.bi,
        { referencia: '2025-12-30', fonte: 'bi_xlsx', importado_em: '2026-01-02T10:00:00Z' },
      ],
    };
    const oficial = {
      ...COMPARATIVO_FIXTURE,
      kpis: {
        ...COMPARATIVO_FIXTURE.kpis,
        realizado_atual: 11719951,
        realizado_base: 11719951 / 1.277,
        variacao_pct: 27.7,
        pct_real_obj_atual: 91.2,
      },
      por_produto: [
        {
          produto: 'auto' as const,
          valor_base: 8000000 / 1.3,
          valor_atual: 8000000,
          variacao_pct: 30,
          fonte: 'grupo' as const,
        },
        COMPARATIVO_FIXTURE.por_produto[1]!,
      ],
    };
    const estimado = {
      ...COMPARATIVO_FIXTURE,
      referencia: '2025-12-30',
      ano_anterior: 2024,
      ano_atual: 2025,
      base_fonte: 'estimativa' as const,
      base_referencia: '2024-12-30',
      fator_estimativa: 0.997,
      kpis: {
        ...COMPARATIVO_FIXTURE.kpis,
        variacao_fonte: 'comparaveis' as const,
        variacao_estimada: true,
      },
    };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      urls.push(url);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(referencias);
      if (url.pathname.endsWith('/producao/comparativo')) {
        return jsonResponse(
          url.searchParams.get('referencia') === '2025-12-30' ? estimado : oficial,
        );
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' });
    expect(screen.getByText(/Total do grupo: R\$\s*11\.719\.951/)).toBeInTheDocument();
    expect(screen.getByText(/\+27,7% contra o mesmo período \(total do grupo\)/)).toBeInTheDocument();
    expect(screen.getByText(/Mesmas corretoras \(2\):/)).toBeInTheDocument();
    expect(screen.getByText(/\+14,6%/)).toBeInTheDocument();
    expect(screen.queryByText('Estimativa')).not.toBeInTheDocument();
    // % do objetivo publicada do grupo e gráfico por produto pelo total do grupo
    expect(screen.getByText('91,2%')).toBeInTheDocument();
    expect(screen.getByText(/Total do grupo \(Auto\)/)).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: 'Referência Mapa/BI' }), {
      target: { value: '2025-12-30' },
    });
    await screen.findByRole('heading', { name: 'Comparativo 2024 × 2025' });
    expect(
      urls.some(
        (u) =>
          u.pathname.endsWith('/producao/comparativo') &&
          u.searchParams.get('referencia') === '2025-12-30',
      ),
    ).toBe(true);
    expect(screen.getByText('Estimativa')).toBeInTheDocument();
    expect(screen.getAllByText(/Estimada: corte de 30\/12\/2024/).length).toBeGreaterThan(0);
    expect(screen.getByText(/mesmas corretoras · só corretoras comparáveis/)).toBeInTheDocument();
    expect(screen.queryByText(/Mesmas corretoras \(2\):/)).not.toBeInTheDocument();
    expect(
      screen.getByText('Recorte comparável: corretoras com base nos dois anos'),
    ).toBeInTheDocument();
  });

  it('ano cheio com total do grupo mostra grupo + mesmas corretoras; sem total do grupo mostra só mesmas corretoras', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    let semGrupo = false;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/comparativo')) {
        if (semGrupo) {
          return jsonResponse({
            ...COMPARATIVO_FIXTURE,
            modo: 'ano_cheio',
            base_fonte: 'ano_cheio',
            base_referencia: '2025-12-30',
            kpis: {
              ...COMPARATIVO_FIXTURE.kpis,
              realizado_atual: 4700000,
              realizado_atual_fonte: 'corretoras',
              realizado_base: 4100000,
              variacao_pct: 14.6,
              variacao_fonte: 'comparaveis',
            },
          });
        }
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          modo: 'ano_cheio',
          base_fonte: 'ano_cheio',
          base_referencia: '2025-12-30',
        });
      }
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);
    await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' }, { timeout: 3000 });
    fireEvent.click(screen.getByRole('button', { name: '2025 ano cheio' }));
    expect(await screen.findByText(/\+17,1% contra o ano todo \(total do grupo\)/)).toBeInTheDocument();
    expect(screen.getByText(/Mesmas corretoras \(2\):/)).toBeInTheDocument();
    unmount();

    semGrupo = true;
    render(<App />);
    await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' }, { timeout: 3000 });
    expect(screen.getByText(/Soma das corretoras: R\$\s*4\.700\.000/)).toBeInTheDocument();
    expect(screen.getByText(/mesmas corretoras · só corretoras comparáveis: 2/)).toBeInTheDocument();
    expect(screen.queryByText(/total do grupo/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Mesmas corretoras \(2\):/)).not.toBeInTheDocument();
  });

  it('rotula a base pela última % oficial + dias úteis (issue #93)', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/comparativo')) {
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          base_fonte: 'ultima_oficial',
          base_referencia: '2026-11-24',
          usa_crescimento_oficial: false,
          kpis: { ...COMPARATIVO_FIXTURE.kpis, variacao_estimada: true },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByText('Estimativa')).toBeInTheDocument();
    expect(
      screen.getAllByText(/Estimada: última % oficial \(24\/11\/2026\) \+ dias úteis de 2025/)
        .length,
    ).toBeGreaterThan(0);
  });

  it('mostra o KPI do grupo quando a lista de corretoras está vazia', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/comparativo')) {
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          linhas: [],
          por_produto: [],
          altas_quedas: [],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('region', { name: 'Indicadores do comparativo' })).toBeVisible();
    expect(screen.getByText(/^Total do grupo:/)).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Nenhuma corretora no recorte' })).toBeVisible();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it.each([409, 200])('permite remover a busca após resposta %i para o recorte', async (status) => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/comparativo')) {
        if (!url.searchParams.has('busca')) return jsonResponse(COMPARATIVO_FIXTURE);
        return status === 409
          ? jsonResponse({ detail: 'Base do ano anterior ausente' }, 409)
          : jsonResponse({ ...COMPARATIVO_FIXTURE, linhas: [] });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' });
    fireEvent.change(screen.getByRole('searchbox', { name: 'Buscar corretora' }), {
      target: { value: 'Sem correspondência' },
    });
    await screen.findByRole('heading', {
      name: status === 409 ? 'Falta a base do ano anterior' : 'Nenhuma corretora no recorte',
    });
    expect(screen.getByRole('region', { name: 'Filtros do comparativo' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Nome, fantasia ou nome no Bradesco')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remover filtro Corretora' }));
    expect(screen.getByRole('searchbox', { name: 'Buscar corretora' })).toHaveValue('');
    expect(await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' })).toBeInTheDocument();
  });

  it('Comparativo exibe nome no Bradesco na tabela quando devolvido pela API', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/comparativo')) {
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          linhas: COMPARATIVO_FIXTURE.linhas.map((l, idx) =>
            idx === 0 ? { ...l, nome: 'Patria Corretora Fictícia', nome_bradesco: 'VIXLOG COR' } : l,
          ),
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByText('Patria Corretora Fictícia (Bradesco: VIXLOG COR)', {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Nome, fantasia ou nome no Bradesco')).toBeInTheDocument();
  });

  it('comercial recebe acesso restrito em /producao/importar e /producao/historico sem chamar API de importações', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/importacoes'),
      ),
    ).toBe(false);
    unmount();

    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao/bradesco/historico');
    const fetchSpy2 = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(
      fetchSpy2.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/producao/importacoes'),
      ),
    ).toBe(false);
  });

  it('administrativo faz upload com referência opcional, vincula ocorrência, exige motivo ao forçar, trata 409 e consulta histórico', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    let confirmCalls = 0;
    let lastConfirmBody: string | null = null;
    let uploadedReferencia: FormDataEntryValue | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/producao/coletas/ultima') && method === 'GET') return jsonResponse(null);
      if (url.includes('/corretores') && method === 'GET') {
        return jsonResponse({
          itens: [
            {
              id: 'corr-alpha',
              tipo: 'pj',
              nome: 'Alpha Corretora Fictícia Ltda',
              documento: '11.***.***/0001-**',
              susep: '20260001',
              etapa: 'ativo',
              responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
              atualizado_em: '2026-11-25T10:00:00Z',
            },
          ],
          total: 1,
          por_etapa: { ativo: 1 },
        });
      }
      if (url.endsWith('/producao/importacoes') && method === 'POST') {
        if (init?.body instanceof FormData) {
          uploadedReferencia = init.body.get('referencia');
        }
        return jsonResponse(PREVIA_DIVERGENTE_FIXTURE, 201);
      }
      if (url.includes('/producao/importacoes/imp-prev-1/confirmar') && method === 'POST') {
        confirmCalls += 1;
        lastConfirmBody = typeof init?.body === 'string' ? init.body : null;
        if (confirmCalls === 1) {
          return jsonResponse({ detail: 'Snapshot ativo alterado' }, 409);
        }
        return jsonResponse(HISTORICO_FIXTURE.itens[0], 200);
      }
      if (url.includes('/producao/importacoes') && method === 'GET') {
        // Segunda linha vira coleta automática: mesmo usuário gravado, rótulo do sistema.
        const [manual, coleta] = HISTORICO_FIXTURE.itens as [ListaItem, ListaItem];
        return jsonResponse({
          ...HISTORICO_FIXTURE,
          itens: [manual, { ...coleta, resumo: { ...coleta.resumo, automatico: true } }],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Importar arquivos de produção' },
      ),
    ).toBeInTheDocument();

    const refUploadInput = screen.getByLabelText(/Referência opcional/i);
    fireEvent.change(refUploadInput, { target: { value: '2026-11-25' } });

    const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]');
    expect(fileInput).not.toBeNull();

    const fakePdf = new File(['%PDF-1.4 ficticio'], 'Mapa_Producao_Ficticio.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(fileInput!, { target: { files: [fakePdf] } });

    // Prévia aparece com total diverge e aviso de substituição; upload enviou referência opcional
    expect(await screen.findByText(/total diverge ✗/i)).toBeInTheDocument();
    expect(uploadedReferencia).toBe('2026-11-25');
    expect(screen.getByText(/substituirá o snapshot ativo/i)).toBeInTheDocument();

    // Botão Confirmar bloqueado até preencher motivo (>= 10 chars)
    const confirmarBtn = screen.getByRole('button', { name: 'Confirmar e publicar' });
    expect(confirmarBtn).toBeDisabled();

    // Vincula ocorrência pendente
    const selectVinculo = screen.getByLabelText(/Vincular Delta Corretora Fictícia/i);
    fireEvent.change(selectVinculo, { target: { value: 'corr-alpha' } });

    // Preenche motivo de forçar
    const motivoInput = screen.getByLabelText(/Motivo para forçar publicação/i);
    fireEvent.change(motivoInput, {
      target: { value: 'Divergência conferida com relatório oficial' },
    });
    expect(confirmarBtn).not.toBeDisabled();

    // 1ª tentativa retorna 409 -> mensagem obrigatória da spec
    fireEvent.click(confirmarBtn);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A produção mudou desde a prévia; gere a prévia de novo.',
    );

    // 2ª tentativa publica com sucesso e envia vínculo + substitui_esperado + motivo
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar e publicar' }));
    expect(await screen.findByText('Publicado')).toBeInTheDocument();
    expect(lastConfirmBody).toContain('imp-ativo-antigo');
    expect(lastConfirmBody).toContain('corr-alpha');

    // Navega para Histórico
    fireEvent.click(screen.getByRole('link', { name: 'Ver histórico' }));
    expect(
      await screen.findByRole('heading', { name: 'Histórico de importações' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Mapa_2026_11_25.pdf')).toBeInTheDocument();
    expect(screen.getByText('Diferença de centavos validada com a assessoria')).toBeInTheDocument();
    expect(screen.getByText('Helena Gestora')).toBeInTheDocument();
    expect(screen.getByText('Coleta automática')).toBeInTheDocument();
    const linhaColeta = screen.getByText('PremioAceito_2026-10.xls').closest('tr');
    expect(linhaColeta).toHaveTextContent('Coleta automática');
    expect(linhaColeta).not.toHaveTextContent('Eva Administrativa');
  });

  it('ao escolher referência depois do upload, atualiza a prévia pela API, exibe substituição e mantém detecção de concorrência (409)', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/importar');
    const uploadedRefs: (FormDataEntryValue | null)[] = [];
    const discardedIds: string[] = [];
    let confirmUrl: string | null = null;
    let confirmBody: Record<string, unknown> | null = null;
    let confirmAttempts = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/coletas/ultima') && method === 'GET') return jsonResponse(null);
      if (url.includes('/corretores') && method === 'GET') {
        return jsonResponse({ itens: [], total: 0, por_etapa: {} });
      }
      if (url.endsWith('/producao/importacoes') && method === 'POST') {
        const refVal = init?.body instanceof FormData ? init.body.get('referencia') : null;
        uploadedRefs.push(refVal);
        if (!refVal) {
          return jsonResponse(PREVIA_BI_SEM_REF_FIXTURE, 201);
        }
        return jsonResponse(PREVIA_BI_COM_SUBSTITUI_FIXTURE, 201);
      }
      if (url.includes('/producao/importacoes/') && method === 'DELETE') {
        discardedIds.push(url.split('/').pop() ?? '');
        return new Response(null, { status: 204 });
      }
      if (url.includes('/confirmar') && method === 'POST') {
        confirmAttempts += 1;
        confirmUrl = url;
        confirmBody = typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : null;
        if (confirmAttempts === 1) {
          return jsonResponse({ detail: 'a produção mudou desde a prévia' }, 409);
        }
        return jsonResponse(HISTORICO_FIXTURE.itens[0], 200);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Importar arquivos de produção' },
      ),
    ).toBeInTheDocument();

    const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]');
    expect(fileInput).not.toBeNull();

    const fakeBi = new File(['xlsx-ficticio'], 'Export_BI_Ficticio.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    fireEvent.change(fileInput!, { target: { files: [fakeBi] } });

    // 1ª prévia sem referência: botão Confirmar bloqueado e sem aviso de substituição ainda
    const refInput = await screen.findByLabelText('Data de referência');
    expect(uploadedRefs).toEqual([null]);
    expect(screen.getByRole('button', { name: 'Confirmar e publicar' })).toBeDisabled();
    expect(screen.queryByText(/substituirá o snapshot ativo/i)).not.toBeInTheDocument();

    // Escolhe a referência depois do upload -> atualiza prévia pela API, descarta a antiga e mostra substituição
    fireEvent.change(refInput, { target: { value: '2026-11-25' } });
    expect(screen.getByRole('button', { name: 'Descartar' })).toBeDisabled();

    expect(await screen.findByText(/substituirá o snapshot ativo/i)).toBeInTheDocument();
    expect(screen.getByText(/Export_BI_Anterior\.xlsx/i)).toBeInTheDocument();
    expect(uploadedRefs).toEqual([null, '2026-11-25']);
    await waitFor(() => {
      expect(discardedIds).toContain('imp-prev-bi-1');
    });

    const confirmarBtn = screen.getByRole('button', { name: 'Confirmar e publicar' });
    expect(confirmarBtn).not.toBeDisabled();

    // 1ª confirmação: envia o substitui_esperado real da prévia atualizada e preserva detecção de 409
    fireEvent.click(confirmarBtn);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A produção mudou desde a prévia; gere a prévia de novo.',
    );
    expect(confirmUrl).toContain('/producao/importacoes/imp-prev-bi-2/confirmar');
    expect(confirmBody).toEqual(
      expect.objectContaining({
        referencia: '2026-11-25',
        substitui_esperado: 'imp-bi-ativo-1',
      }),
    );

    // 2ª confirmação: publica com sucesso
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar e publicar' }));
    expect(await screen.findByText('Publicado')).toBeInTheDocument();
  });

  it('escapa nome de corretora com HTML no tooltip de Maiores altas e quedas', async () => {
    const nomeMalicioso = 'Corretora <img src=x onerror="window.__xss=1">';
    window.history.replaceState(null, '', '/producao/bradesco/comparativo');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/comparativo')) {
        return jsonResponse({
          ...COMPARATIVO_FIXTURE,
          altas_quedas: [
            {
              corretor_id: 'corr-xss',
              nome: nomeMalicioso,
              valor_atual: 120000,
              valor_base: 80000,
              diferenca: 40000,
              base_estimada: false,
            },
          ],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByRole('heading', { name: 'Comparativo 2025 × 2026' });

    const variacaoEl = screen.getByRole('img', { name: 'Maiores altas e quedas em reais' });
    // o gráfico nasce num efeito, depois do título
    const chart = await vi.waitFor(() => {
      const instancia = echarts.getInstanceByDom(variacaoEl);
      if (!instancia) throw new Error('gráfico ainda não montado');
      return instancia;
    });
    const fmt = (chart.getOption().tooltip as Array<{ formatter: (p: unknown) => string }>)[0]!.formatter;

    const host = document.createElement('div');
    host.innerHTML = fmt([{ dataIndex: 0 }]);

    expect(host.querySelector('img')).toBeNull();
    expect(host.innerHTML).toContain('&lt;img');
  });
});
