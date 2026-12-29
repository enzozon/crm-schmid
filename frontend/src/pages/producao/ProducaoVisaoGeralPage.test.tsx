import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import * as echarts from 'echarts/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { VisaoGeralRitmo } from './VisaoGeralRitmo';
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

describe('ProducaoVisaoGeralPage (/producao/bradesco)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('exibe estado vazio sem CTA ou abas de carga para comercial', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');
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
    window.history.replaceState(null, '', '/producao/bradesco');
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
      ),
    ).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Importar arquivos' })).toHaveAttribute(
      'href',
      '/producao/bradesco/importar',
    );
    expect(screen.getByRole('link', { name: 'Histórico' })).toHaveAttribute(
      'href',
      '/producao/bradesco/historico',
    );
  });

  it('permite tentar novamente após erro nas referências', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');
    let falhar = true;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) {
        return falhar ? jsonResponse({}, 500) : jsonResponse(REFERENCIAS_VAZIAS);
      }
      return new Response(null, { status: 404 });
    });
    render(<App />);
    const retry = await screen.findByRole('button', { name: 'Tentar novamente' });
    expect(screen.queryByText('Nenhuma produção importada')).toBeNull();
    falhar = false;
    fireEvent.click(retry);
    expect(await screen.findByText('Nenhuma produção importada')).toBeVisible();
  });

  it.each([GESTOR_ME, COMERCIAL_ME])('separa produção e ritmo para $papel no mês', async (me) => {
    window.history.replaceState(null, '', '/producao/bradesco?periodo=mes');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return jsonResponse(me);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      if (url.includes('/producao/visao-geral')) return jsonResponse({
        ...VISAO_GERAL_FIXTURE,
        escopo: me.papel === 'comercial' ? 'carteira' : 'grupo',
        ritmo_meta: {
          referencia: '2026-11-25', dias_uteis_mes: 20, dias_uteis_ate_ref: 17, dias_uteis_restantes: 3,
          linhas: [{ produto: 'total', realizado: 480000, objetivo: 500000, pct_atingido: 96,
            esperado: 425000, diferenca: 55000, diferenca_pct: 12.94, selo: 'a_frente',
            falta_por_dia: 6666.67, semanas: [] }],
        },
        insights: [{codigo: 'top5', icone: 'grafico', texto: 'As cinco maiores concentram 90% do PEL positivo'}],
      });
      return new Response(null, { status: 404 });
    });
    render(<App />);
    const ritmo = await screen.findByRole('region', { name: 'Ritmo da meta no mês' });
    const resumo = screen.getByLabelText('Resultado principal da produção');
    const indicadores = screen.getByLabelText('Indicadores principais');
    expect(resumo.nextElementSibling).toBe(indicadores);
    expect(indicadores.nextElementSibling).toBe(ritmo);
    expect(ritmo.parentElement).toHaveClass('vg');
    expect(ritmo.nextElementSibling).toContainElement(screen.getByLabelText('Corretoras que pedem atenção'));
    const blocos = [
      'Corretoras que pedem atenção', 'Mix por produto', 'Ranking de corretoras',
      'Evolução mensal · prêmio aceito', 'Destaques',
    ].map((name) => screen.getByRole('region', { name }));
    blocos.forEach((bloco, i) => {
      const seguinte = blocos[i + 1];
      if (seguinte) expect(bloco.compareDocumentPosition(seguinte)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    });
    expect(resumo).not.toHaveTextContent(/meta|objetivo/i);
    expect(indicadores).not.toHaveTextContent(/meta|objetivo/i);
    expect(ritmo).toHaveTextContent('96,0%');
    expect(screen.getByText(/As cinco maiores concentram/)).toHaveTextContent('da produção líquida positiva');
    if (me.papel === 'comercial') {
      expect(ritmo).toHaveTextContent('grupo inteiro no mês');
      expect(ritmo).toHaveTextContent('Objetivo publicado · Mês · sua carteira');
    } else {
      expect(ritmo).not.toHaveTextContent('Objetivo publicado');
    }
  });

  it('mostra o percentual publicado mesmo sem objetivo em reais', () => {
    render(<VisaoGeralRitmo ritmo={null} outroRecorte={false} recorte="Ano" mostrarObjetivo
      objetivo={null} percentual={{ valor: 87.5, fonte: 'bi_xlsx' }} />);
    const bloco = screen.getByRole('region', { name: 'Ritmo da meta no mês' });
    expect(bloco).toHaveTextContent('87,5% atingido');
    expect(bloco).toHaveTextContent('BI');
    expect(bloco).not.toHaveTextContent('R$');
  });

  it('trata cenário só PA (sem Mapa/BI): mostra aviso e métricas PEL como traço sem usar PA como PEL', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');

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
        /evolução e prêmio aceito seguem disponíveis/i,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('Não há meta mensal do grupo para esta referência.')).toBeVisible();
    expect(within(screen.getByLabelText('Resultado principal da produção')).getByText('Fora da conta')).toBeVisible();
    expect(
      within(screen.getByLabelText('Indicadores principais')).getByText('R$ 210 mil'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', { name: 'Gráfico de evolução mensal de prêmio aceito' }),
    ).toBeInTheDocument();
  });

  it('aplica cross-filter por produto com chips removíveis, exibe % oficial sem recálculo e abre Ficha via drill-down', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/visao-geral')) {
        // nomes de ícone como o backend envia
        return jsonResponse({
          ...VISAO_GERAL_FIXTURE,
          insights: VISAO_GERAL_FIXTURE.insights.map((ins, i) => ({
            ...ins,
            icone: i === 0 ? 'trofeu' : 'grafico',
          })),
        });
      }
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
      await screen.findByRole('heading', { name: 'Visão geral da produção' }),
    ).toBeInTheDocument();
    // % Real/Obj publicado (115,4%) sem recálculo
    expect(within(screen.getByRole('region', { name: 'Ritmo da meta no mês' })).getByText('115,4% atingido')).toBeInTheDocument();
    // Rótulo BI em KPI complementado pelo BI (Itens)
    expect(screen.getByText('BI')).toBeInTheDocument();
    // Nunca expõe segurado na Visão geral
    expect(screen.queryByText('SEGURADO-MARCADOR-TESTE')).not.toBeInTheDocument();
    // Insights: o nome do ícone vira SVG, nunca texto
    expect(screen.queryByText('trofeu')).not.toBeInTheDocument();
    expect(screen.queryByText('grafico')).not.toBeInTheDocument();
    const badges = document.querySelectorAll('.insights-badge');
    expect(badges).toHaveLength(2);
    badges.forEach((b) => expect(b.querySelector('svg')).not.toBeNull());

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
    fireEvent.click(screen.getByRole('button', { name: 'Abrir ficha de Gama Corretora Fictícia' }));
    expect(
      await screen.findByRole('heading', { name: 'Gama Corretora Fictícia' }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/producao/bradesco/corretoras/corr-gama');
  });

  it('abre o PA na competência mais recente e o seletor envia a referência Mapa/BI escolhida', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');
    const urls: URL[] = [];
    const referencias = {
      ...REFERENCIAS_ATIVAS,
      bi: [
        ...REFERENCIAS_ATIVAS.bi,
        { referencia: '2025-12-30', fonte: 'bi_xlsx' as const, importado_em: '2026-01-02T10:00:00Z' },
      ],
    };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      urls.push(url);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(referencias);
      if (url.pathname.endsWith('/producao/visao-geral')) return jsonResponse(VISAO_GERAL_FIXTURE);
      if (url.pathname.endsWith('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      return new Response(null, { status: 404 });
    });
    const visoes = () => urls.filter((u) => u.pathname.endsWith('/producao/visao-geral'));

    render(<App />);
    await screen.findByRole('heading', { name: 'Visão geral da produção' });
    expect(screen.getByRole('combobox', { name: 'Competência do prêmio aceito' })).toHaveValue(
      '2026-10-01',
    );
    expect(visoes().every((u) => u.searchParams.get('competencia_pa') !== '2026-09-01')).toBe(true);
    expect(visoes()[0]?.searchParams.get('referencia')).toBe('2026-11-25');
    expect(visoes()[0]?.searchParams.get('periodo')).toBe('ano');
    expect(window.location.search).toBe('?periodo=ano');
    expect(screen.getByRole('button', { name: 'Acumulado do ano' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByPlaceholderText('Nome, fantasia ou nome no Bradesco')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: 'Referência Mapa/BI' }), {
      target: { value: '2025-12-30' },
    });
    await waitFor(() => {
      expect(visoes().some((u) => u.searchParams.get('referencia') === '2025-12-30')).toBe(true);
    });
  });

  it('escapa nome de corretora com HTML nos tooltips de Pareto, Mapa de calor e Treemap', async () => {
    const nomeMalicioso = 'Corretora <img src=x onerror="window.__xss=1">';
    window.history.replaceState(null, '', '/producao/bradesco');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.includes('/producao/visao-geral')) {
        return jsonResponse({
          ...VISAO_GERAL_FIXTURE,
          pareto: {
            n80: 1,
            total_positivas: 1,
            pontos: [{ ordem: 1, corretor_id: 'corr-xss', nome: nomeMalicioso, acumulado_pct: 100 }],
          },
          heatmap: [
            { corretor_id: 'corr-xss', nome: nomeMalicioso, auto: 100000, residencial: 0, demais_re: 0 },
          ],
          treemap: [
            {
              produto: 'auto',
              total: 100000,
              itens: [{ corretor_id: 'corr-xss', nome: nomeMalicioso, valor: 100000 }],
            },
          ],
        });
      }
      if (url.includes('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    const { container } = render(<App />);
    await screen.findByRole('heading', { name: 'Visão geral da produção' });

    async function abrirAnalise(botao: RegExp, grafico: string) {
      const abrir = screen.getByRole('button', { name: botao });
      expect(abrir).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(abrir);
      const el = await screen.findByRole('img', { name: grafico });
      return waitFor(() => {
        const chart = echarts.getInstanceByDom(el);
        if (!chart) throw new Error('gráfico ainda não montado');
        return (chart.getOption().tooltip as Array<{ formatter: (p: unknown) => string }>)[0]!.formatter;
      });
    }
    const paretoFmt = await abrirAnalise(/Concentração/, 'Gráfico de Pareto da concentração da produção');
    const heatmapFmt = await abrirAnalise(/Mapa de calor/, 'Mapa de calor de corretoras por produto');
    const treemapFmt = await abrirAnalise(/Composição por produto/, 'Treemap de composição por produto e corretora');

    const host = document.createElement('div');
    host.innerHTML = [
      paretoFmt([{ dataIndex: 0 }]),
      heatmapFmt({ value: [0, 0, 100000] }),
      treemapFmt({
        name: nomeMalicioso,
        value: 100000,
        treePathInfo: [{ name: 'Auto' }, { name: nomeMalicioso }],
      }),
      treemapFmt({
        name: nomeMalicioso,
        value: 100000,
      }),
    ].join('');

    expect(host.querySelector('img')).toBeNull();
    expect(container.querySelector('img[src="x"]')).toBeNull();
    expect(host.innerHTML).toContain('&lt;img');
  });

  it('prevalece periodo da URL, navega com voltar/avançar e exibe nome no Bradesco', async () => {
    window.history.replaceState(null, '', '/producao/bradesco?periodo=mes');
    const urls: URL[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      urls.push(url);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/visao-geral')) {
        return jsonResponse({
          ...VISAO_GERAL_FIXTURE,
          ranking: VISAO_GERAL_FIXTURE.ranking.map((r) =>
            r.corretor_id === 'corr-gama' ? { ...r, nome_bradesco: 'VIXLOG COR' } : r,
          ),
        });
      }
      if (url.pathname.endsWith('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByRole('heading', { name: 'Visão geral da produção' }, { timeout: 3000 });

    expect(window.location.search).toBe('?periodo=mes');
    expect(screen.getByRole('button', { name: 'Mês' })).toHaveAttribute('aria-pressed', 'true');
    const visoes = () => urls.filter((u) => u.pathname.endsWith('/producao/visao-geral'));
    expect(visoes()[0]?.searchParams.get('periodo')).toBe('mes');
    expect(screen.getByText(/No Bradesco: VIXLOG COR/)).toBeInTheDocument();

    // Troca para Ano -> atualiza URL com pushState
    fireEvent.click(screen.getByRole('button', { name: 'Acumulado do ano' }));
    await waitFor(() => {
      expect(window.location.search).toBe('?periodo=ano');
      expect(visoes().some((u) => u.searchParams.get('periodo') === 'ano')).toBe(true);
    });

    // Simula voltar do navegador -> volta para mes
    window.history.replaceState(null, '', '/producao/bradesco?periodo=mes');
    fireEvent(window, new PopStateEvent('popstate'));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Mês' })).toHaveAttribute('aria-pressed', 'true');
    });
  });
});
