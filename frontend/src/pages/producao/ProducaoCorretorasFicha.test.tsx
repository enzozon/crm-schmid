import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import {
  COMERCIAL_ME,
  CORRETORAS_PRODUCAO_FIXTURE,
  EVOLUCAO_FIXTURE,
  FICHA_CORRETORA_FIXTURE,
  GESTOR_ME,
  PARCELAS_FIXTURE,
  REFERENCIAS_ATIVAS,
} from '../../test/fixtures/producaoFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ProducaoCorretorasPage e ProducaoFichaPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('ordena tabela com aria-sort, renderiza sparklines e exporta CSV com mesmos filtros e sem segurado', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/corretoras');
    const requestedUrls: string[] = [];
    let csvBaixado = '';

    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockImplementation((blob: Blob | MediaSource) => {
        if (blob instanceof Blob) {
          void blob.text().then((txt) => {
            csvBaixado = txt;
          });
        }
        return 'blob:corretoras-teste';
      });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});

    const csvFicticio =
      '\uFEFFCorretora;Auto;Residencial;Demais RE;Total PEL;Itens;% obj.;Prêmio aceito\r\n' +
      '"Alpha Corretora Fictícia Ltda";220000,00;65000,00;45000,00;330000,00;210;118,20;130000,00\r\n';

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/corretoras.csv')) {
        return new Response(csvFicticio, {
          status: 200,
          headers: {
            'Content-Type': 'text/csv;charset=utf-8',
            'Content-Disposition': 'attachment; filename="corretoras_mes_2026-11-25.csv"',
          },
        });
      }
      if (url.includes('/producao/corretoras')) return jsonResponse(CORRETORAS_PRODUCAO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText('Alpha Corretora Fictícia Ltda'),
    ).toBeInTheDocument();
    const linhaAlpha = screen.getByText('Alpha Corretora Fictícia Ltda').closest('tr');
    expect(linhaAlpha).not.toBeNull();
    expect(within(linhaAlpha!).getByText('BI')).toBeInTheDocument();
    expect(screen.getByText('Não vinculada')).toBeInTheDocument();
    // Sparkline SVG inline presente
    expect(
      screen.getByRole('img', { name: 'Tendência de prêmio aceito de Alpha Corretora Fictícia Ltda' }),
    ).toBeInTheDocument();
    // Nunca exibe segurado na lista
    expect(screen.queryByText('SEGURADO-MARCADOR-TESTE')).not.toBeInTheDocument();

    // Ordenação atual em Total PEL desc
    const thTotal = screen.getByRole('button', { name: /Total PEL/i }).closest('th');
    expect(thTotal).toHaveAttribute('aria-sort', 'descending');

    // Ordena por nome
    fireEvent.click(screen.getByRole('button', { name: /Corretora/i }));
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('ordem=nome%3Aasc'))).toBe(true);
    });

    // Filtra por Auto e exporta CSV com os mesmos parâmetros
    const prodGroup = screen.getByRole('group', { name: 'Produto' });
    fireEvent.click(within(prodGroup).getByRole('button', { name: 'Auto' }));
    await waitFor(() => {
      expect(screen.getByText('Produto: Auto')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Exportar CSV' }));
    await waitFor(() => {
      const csvCall = requestedUrls.find((u) => u.includes('/producao/corretoras.csv'));
      expect(csvCall).toBeTruthy();
      expect(csvCall).toContain('produto=auto');
      expect(csvCall).toContain('ordem=nome%3Aasc');
    });
    expect(createObjectUrlSpy).toHaveBeenCalled();
    await waitFor(() => {
      expect(csvBaixado).toContain('Alpha Corretora Fictícia Ltda');
    });
    expect(csvBaixado).not.toContain('SEGURADO-MARCADOR-TESTE');
    expect(csvBaixado.toLowerCase()).not.toContain('segurado');
  });

  it('Ficha exibe segurado somente aqui, envia busca no corpo POST (nunca na URL), envia competencia_pa e rotula fonte/nulo por produto', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/corretoras/corr-alpha');
    const parcelasRequests: Array<{ url: string; method: string; body: string | null }> = [];
    const fichaUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      if (url.includes('/parcelas/consulta')) {
        parcelasRequests.push({
          url,
          method,
          body: typeof init?.body === 'string' ? init.body : null,
        });
        return jsonResponse(PARCELAS_FIXTURE);
      }
      if (url.includes('/producao/corretoras/corr-alpha')) {
        fichaUrls.push(url);
        return jsonResponse(FICHA_CORRETORA_FIXTURE);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Alpha Corretora Fictícia Ltda' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Abrir na Carteira' })).toHaveAttribute(
      'href',
      '/corretores/corr-alpha',
    );
    expect(screen.queryByRole('button', { name: /Exportar CSV/i })).not.toBeInTheDocument();
    expect(await screen.findByText('SEGURADO-MARCADOR-TESTE')).toBeInTheDocument();

    // Detalhamento por produto: mês nulo mostra "—" e fonte_ano BI exibe rótulo discreto
    const tabelaProdutos = screen.getByRole('table', {
      name: 'Detalhamento de produção por produto',
    });
    const linhaRes = within(tabelaProdutos).getByText('Residencial').closest('tr');
    expect(linhaRes).not.toBeNull();
    expect(within(linhaRes!).getByText('—')).toBeInTheDocument();
    expect(within(linhaRes!).getByText('BI')).toBeInTheDocument();

    // Troca de competência envia competencia_pa para a Ficha e para Parcelas
    const selectComp = screen.getByLabelText('Competência das parcelas');
    fireEvent.change(selectComp, { target: { value: '2026-09-01' } });
    await waitFor(() => {
      expect(fichaUrls.some((u) => u.includes('competencia_pa=2026-09-01'))).toBe(true);
    });

    // Busca por segurado vai no corpo POST, nunca na URL
    const buscaInput = screen.getByLabelText('Buscar segurado ou apólice');
    fireEvent.change(buscaInput, { target: { value: 'SEGURADO-MARCADOR-TESTE' } });
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));

    await waitFor(() => {
      expect(parcelasRequests.some((r) => r.body?.includes('SEGURADO-MARCADOR-TESTE'))).toBe(true);
    });
    const ultima = parcelasRequests[parcelasRequests.length - 1]!;
    expect(ultima.method).toBe('POST');
    expect(ultima.url).not.toContain('SEGURADO-MARCADOR-TESTE');
    expect(ultima.url).not.toContain('busca=');
    expect(ultima.body).toContain('SEGURADO-MARCADOR-TESTE');
    expect(await screen.findByText(/\(filtrado\)/i)).toBeInTheDocument();
  });

  it('abre em Ano com periodo na URL, exibe nome no Bradesco, Prêmio aceito no ano e selos distintos', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/corretoras');
    const urls: URL[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      urls.push(url);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/corretoras')) {
        return jsonResponse({
          ...CORRETORAS_PRODUCAO_FIXTURE,
          itens: [
            {
              ...CORRETORAS_PRODUCAO_FIXTURE.itens[0]!,
              nome: 'Patria Corretora Fictícia',
              nome_bradesco: 'VIXLOG COR',
              premio_aceito_ano: 987000,
              status: 'sem_mes',
            },
            {
              ...CORRETORAS_PRODUCAO_FIXTURE.itens[1]!,
              premio_aceito_ano: null,
              status: 'fora_pel',
            },
          ],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByText('Patria Corretora Fictícia (Bradesco: VIXLOG COR)', {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(window.location.search).toBe('?periodo=ano');
    expect(screen.getByRole('button', { name: 'Acumulado do ano' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByPlaceholderText('Nome, fantasia ou nome no Bradesco')).toBeInTheDocument();

    // Coluna Prêmio aceito no ano (valor e traço) + ordenação
    expect(screen.getByRole('button', { name: /Prêmio aceito no ano/i })).toBeInTheDocument();
    expect(screen.getByText('R$ 987.000')).toBeInTheDocument();
    const linhaBeta = screen.getByText('Beta Seguros Fictícia').closest('tr')!;
    expect(within(linhaBeta).getByText('Fora do Mapa/BI')).toBeInTheDocument();

    // Selo Sem produção no mês distinto de Fora do Mapa/BI
    const seloSemMes = screen.getByText('Sem produção no mês');
    const seloFora = screen.getByText('Fora do Mapa/BI');
    expect(seloSemMes.className).not.toBe(seloFora.className);

    fireEvent.click(screen.getByRole('button', { name: /Prêmio aceito no ano/i }));
    await waitFor(() => {
      expect(
        urls.some(
          (u) =>
            u.pathname.endsWith('/producao/corretoras') &&
            u.searchParams.get('ordem') === 'premio_aceito_ano:desc' &&
            u.searchParams.get('periodo') === 'ano',
        ),
      ).toBe(true);
    });

    // Troca para Mês e volta pelo navegador
    fireEvent.click(screen.getByRole('button', { name: 'Mês' }));
    await waitFor(() => {
      expect(window.location.search).toBe('?periodo=mes');
    });
    window.history.replaceState(null, '', '/producao/bradesco/corretoras?periodo=ano');
    fireEvent(window, new PopStateEvent('popstate'));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Acumulado do ano' })).toHaveAttribute(
        'aria-pressed',
        'true',
      );
    });
  });

  it('Ficha respeita nome_bradesco se a API devolver', async () => {
    window.history.replaceState(null, '', '/producao/bradesco/corretoras/corr-alpha');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      if (url.includes('/parcelas/consulta')) return jsonResponse(PARCELAS_FIXTURE);
      if (url.includes('/producao/corretoras/corr-alpha')) {
        return jsonResponse({ ...FICHA_CORRETORA_FIXTURE, nome_bradesco: 'VIXLOG COR' });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByRole('heading', { name: 'Alpha Corretora Fictícia Ltda (Bradesco: VIXLOG COR)' }),
    ).toBeInTheDocument();
  });
});
