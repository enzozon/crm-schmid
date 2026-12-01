import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import {
  ADMIN_ME,
  COMERCIAL_ME,
  EVOLUCAO_FIXTURE,
  FICHA_CORRETORA_FIXTURE,
  GESTOR_ME,
  PARCELAS_FIXTURE,
  REFERENCIAS_ATIVAS,
  REFERENCIAS_SO_PA,
  REFERENCIAS_VAZIAS,
  VISAO_GERAL_FIXTURE,
  VISAO_GERAL_SO_PA_FIXTURE,
} from '../../test/fixtures/producaoFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ProducaoVisaoGeralPage (/producao)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('exibe estado vazio sem CTA ou abas de carga para comercial', async () => {
    window.history.replaceState(null, '', '/producao');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_VAZIAS);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Nenhuma produção importada' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        /Aguarde a importação dos relatórios pelo gestor ou administrativo/i,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Importar/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Histórico/i })).not.toBeInTheDocument();
  });

  it('exibe estado vazio com CTA Importar e subnav completo para administrativo', async () => {
    window.history.replaceState(null, '', '/producao');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_VAZIAS);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Nenhuma produção importada' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Importar arquivos' })).toHaveAttribute(
      'href',
      '/producao/importar',
    );
    expect(screen.getByRole('link', { name: 'Histórico' })).toHaveAttribute(
      'href',
      '/producao/historico',
    );
  });

  it('trata cenário só PA (sem Mapa/BI): mostra aviso e métricas PEL como traço sem usar PA como PEL', async () => {
    window.history.replaceState(null, '', '/producao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_SO_PA);
      if (url.includes('/producao/visao-geral')) return jsonResponse(VISAO_GERAL_SO_PA_FIXTURE);
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByText(
        /Evolução e parcelas de prêmio aceito seguem disponíveis/i,
        {},
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(/Produção \(Mapa\/BI\) não importada para esta data/i).length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      within(screen.getByLabelText('Indicadores principais')).getByText('R$ 210 mil'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', { name: 'Gráfico de evolução mensal de prêmio aceito' }),
    ).toBeInTheDocument();
  });

  it('aplica cross-filter por produto com chips removíveis, exibe % oficial sem recálculo e abre Ficha via drill-down', async () => {
    window.history.replaceState(null, '', '/producao');
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/visao-geral')) return jsonResponse(VISAO_GERAL_FIXTURE);
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      if (url.includes('/producao/corretoras/corr-gama/parcelas/consulta')) {
        return jsonResponse(PARCELAS_FIXTURE);
      }
      if (url.includes('/producao/corretoras/corr-gama')) {
        return jsonResponse({
          ...FICHA_CORRETORA_FIXTURE,
          corretor_id: 'corr-gama',
          nome: 'Gama Corretora Fictícia',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Visão geral da produção' }, { timeout: 3000 }),
    ).toBeInTheDocument();
    // % Real/Obj publicado (115,4%) sem recálculo
    expect(screen.getByText('115,4%')).toBeInTheDocument();
    // Rótulo BI em KPI complementado pelo BI (Itens)
    expect(screen.getByText('BI')).toBeInTheDocument();
    // Nunca expõe segurado na Visão geral
    expect(screen.queryByText('SEGURADO-MARCADOR-TESTE')).not.toBeInTheDocument();

    // Cross-filter por produto via atalho do Mix
    const mixGroup = screen.getByRole('group', { name: 'Atalho de filtro por produto' });
    fireEvent.click(within(mixGroup).getByRole('button', { name: /Auto/i }));

    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes('/producao/visao-geral') && u.includes('produto=auto')),
      ).toBe(true);
    });
    expect(screen.getByText('Produto: Auto')).toBeInTheDocument();

    // Limpar filtros remove o chip
    fireEvent.click(screen.getByRole('button', { name: 'Limpar filtros' }));
    await waitFor(() => {
      expect(screen.queryByText('Produto: Auto')).not.toBeInTheDocument();
    });

    // Drill-down na tabela Pede atenção abre a Ficha da corretora
    fireEvent.click(screen.getByRole('button', { name: 'Gama Corretora Fictícia' }));
    expect(
      await screen.findByRole('heading', { name: 'Gama Corretora Fictícia' }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/producao/corretoras/corr-gama');
  });
});
