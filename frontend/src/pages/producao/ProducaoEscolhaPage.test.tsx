import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { clearQueryCache } from '../../api/queryCache';
import type { components } from '../../api/schema';
import {
  ADMIN_ME,
  COMPARATIVO_FIXTURE,
  CORRETORAS_PRODUCAO_FIXTURE,
  EVOLUCAO_FIXTURE,
  FICHA_CORRETORA_FIXTURE,
  GESTOR_ME,
  HISTORICO_FIXTURE,
  NAO_VINCULADOS_FIXTURE,
  PARCELAS_FIXTURE,
  RAMOS_INTERNOS_FIXTURE,
  REFERENCIAS_ATIVAS,
  REFERENCIAS_VAZIAS,
  VINCULOS_FIXTURE,
  VISAO_GERAL_FIXTURE,
} from '../../test/fixtures/producaoFixtures';

type ConsultaJustos = components['schemas']['ConsultaJustos'];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const JUSTOS_CONSULTA_FIXTURE: ConsultaJustos = {
  comissao_visivel: true,
  vigente: {
    id: 'imp-justos-1',
    usuario_id: 'u-com-1',
    origem: 'portal',
    importado_em: '2026-12-22T08:30:00Z',
    ativa: true,
    competencias_publicadas: ['2026-11-01'],
    competencias_pendentes: ['2026-12-01'],
    competencias_fora: [],
    pacote: {
      schema_version: 1,
      insurer: 'justos',
      unit: 'BRL_cent',
      concept: 'premio_liquido_por_emissao',
      generated_at: '2026-12-22T08:30:00Z',
      start: '2026-11-01',
      end: '2026-12-22',
      state: 'homologado',
      coverage: 'homologada',
      manifest_sha256: 'a'.repeat(64),
      financial_snapshot_sha256: 'b'.repeat(64),
      blockers: { documents: 0, unlinked_movements: 0, source_absences: 0, technical_errors: 0 },
      days: [{ date: '2026-12-22', premium_cents: 14000000, documents: 10, adjustment_cents: 0 }],
      months: [
        {
          month: '2026-11-01',
          premium_cents: 13000000,
          adjustment_cents: 0,
          documents: 12,
          movement_cents: 0,
          movement_rows: 0,
          commission_csv_cents: null,
          commission_panel_cents: 1800000,
          commission_provisional: false,
        },
        {
          month: '2026-12-01',
          premium_cents: 14000000,
          adjustment_cents: 0,
          documents: 14,
          movement_cents: 0,
          movement_rows: 0,
          commission_csv_cents: null,
          commission_panel_cents: 2200000,
          commission_provisional: true,
        },
      ],
    },
  },
  oficial: [],
};

const VISAO_ANO_FIXTURE = {
  ...VISAO_GERAL_FIXTURE,
  periodo: 'ano' as const,
  kpis: {
    ...VISAO_GERAL_FIXTURE.kpis,
    realizado: { valor: 19400000, fonte: 'mapa_pdf' as const },
  },
};

describe('ProducaoEscolhaPage (/producao)', () => {
  afterEach(() => {
    clearQueryCache();
    vi.restoreAllMocks();
  });

  it('exibe cartões independentes para Bradesco e Justos sem somar valores entre si', async () => {
    window.history.replaceState(null, '', '/producao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/visao-geral')) {
        return jsonResponse(
          url.searchParams.get('periodo') === 'ano' ? VISAO_ANO_FIXTURE : VISAO_GERAL_FIXTURE,
        );
      }
      if (url.pathname.endsWith('/metas/configuracao')) {
        return jsonResponse({
          editor: true,
          codigo_comercial: null,
          vigencias: [],
          aliases: [],
          datas: [],
          seguradoras: [],
          pessoas: [],
        });
      }
      if (url.pathname.endsWith('/justos/renda/titulares')) {
        return jsonResponse([
          { id: 'u-com-1', nome: 'Bruno Comercial', codigo_comercial: 'C01', ativo: true },
        ]);
      }
      if (url.pathname.endsWith('/justos/renda')) return jsonResponse(JUSTOS_CONSULTA_FIXTURE);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Produção' })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe('Produção · CRM Schmid'));
    expect(screen.getByRole('link', { name: 'Produção' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('note')).toHaveTextContent(/nunca são somados/i);

    const bradescoCard = screen.getByRole('article', { name: 'Bradesco' });
    expect(within(bradescoCard).getByRole('img', { name: 'Bradesco' })).toHaveAttribute(
      'src',
      '/seguradoras/bradesco.svg',
    );
    expect(
      await within(bradescoCard).findByText('R$ 480.000'),
    ).toBeInTheDocument();
    expect(within(bradescoCard).getByText('R$ 19.400.000')).toBeInTheDocument();
    expect(within(bradescoCard).getByText(/Realizado do grupo no Power BI/i)).toBeInTheDocument();
    expect(within(bradescoCard).getByRole('link', { name: /Abrir Bradesco/i })).toHaveAttribute(
      'href',
      '/producao/bradesco',
    );

    const justosCard = screen.getByRole('article', { name: 'Justos' });
    expect(within(justosCard).getByRole('img', { name: 'Justos' })).toHaveAttribute(
      'src',
      '/seguradoras/justos.svg',
    );
    expect(await within(justosCard).findByText('R$ 140.000,00')).toBeInTheDocument();
    expect(within(justosCard).getByText('R$ 270.000,00')).toBeInTheDocument();
    expect(within(justosCard).getByText('Publicada em parte')).toBeInTheDocument();
    expect(
      within(justosCard).getByText(/Prêmio cheio na emissão das apólices/i),
    ).toBeInTheDocument();
    expect(within(justosCard).getByRole('link', { name: /Abrir Justos/i })).toHaveAttribute(
      'href',
      '/producao/justos',
    );
    expect(screen.getByRole('link', { name: /Abrir Ezze/i })).toHaveAttribute(
      'href',
      '/producao/ezze',
    );

    // Garante que nenhum valor somado entre Bradesco e Justos é exibido
    const texto = document.body.textContent ?? '';
    expect(texto).not.toContain('620.000');
    expect(texto).not.toContain('19.670.000');
  });

  it.each([
    { publicadas: [], pendentes: ['2026-12-01'], selo: 'Em conferência' },
    { publicadas: ['2026-12-01'], pendentes: [], selo: 'Publicada' },
  ])('mostra o selo $selo da Justos', async ({ publicadas, pendentes, selo }) => {
    window.history.replaceState(null, '', '/producao');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/metas/configuracao')) return jsonResponse({ editor: true });
      if (url.pathname.endsWith('/justos/renda/titulares')) return jsonResponse([{ id: 'u-com-1' }]);
      if (url.pathname.endsWith('/justos/renda')) {
        return jsonResponse({
          ...JUSTOS_CONSULTA_FIXTURE,
          vigente: {
            ...JUSTOS_CONSULTA_FIXTURE.vigente,
            competencias_publicadas: publicadas,
            competencias_pendentes: pendentes,
          },
        });
      }
      return new Response(null, { status: 404 });
    });
    render(<App />);
    const card = await screen.findByRole('article', { name: 'Justos' });
    expect(await within(card).findByText(selo)).toBeInTheDocument();
  });

  it('falha e tenta novamente em um cartão de cada vez sem derrubar o outro', async () => {
    window.history.replaceState(null, '', '/producao');
    let tentativasBradesco = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) {
        tentativasBradesco += 1;
        if (tentativasBradesco === 1) return new Response(null, { status: 500 });
        return jsonResponse(REFERENCIAS_ATIVAS);
      }
      if (url.pathname.endsWith('/producao/visao-geral')) {
        return jsonResponse(
          url.searchParams.get('periodo') === 'ano' ? VISAO_ANO_FIXTURE : VISAO_GERAL_FIXTURE,
        );
      }
      if (url.pathname.endsWith('/metas/configuracao')) {
        return jsonResponse({
          editor: true,
          codigo_comercial: null,
          vigencias: [],
          aliases: [],
          datas: [],
          seguradoras: [],
          pessoas: [],
        });
      }
      if (url.pathname.endsWith('/justos/renda/titulares')) {
        return jsonResponse([
          { id: 'u-com-1', nome: 'Bruno Comercial', codigo_comercial: 'C01', ativo: true },
        ]);
      }
      if (url.pathname.endsWith('/justos/renda')) return jsonResponse(JUSTOS_CONSULTA_FIXTURE);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const bradescoCard = await screen.findByRole('article', { name: 'Bradesco' });
    const justosCard = screen.getByRole('article', { name: 'Justos' });

    expect(
      await within(bradescoCard).findByText('Não foi possível carregar os dados do Bradesco.'),
    ).toBeInTheDocument();
    expect(await within(justosCard).findByText('R$ 140.000,00')).toBeInTheDocument();

    fireEvent.click(within(bradescoCard).getByRole('button', { name: 'Tentar novamente' }));
    expect(await within(bradescoCard).findByText('R$ 480.000')).toBeInTheDocument();
    expect(within(justosCard).getByText('R$ 140.000,00')).toBeInTheDocument();
  });

  it('falha no cartão da Justos preserva o cartão do Bradesco e recupera ao tentar novamente', async () => {
    window.history.replaceState(null, '', '/producao');
    let tentativasJustos = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/visao-geral')) {
        return jsonResponse(
          url.searchParams.get('periodo') === 'ano' ? VISAO_ANO_FIXTURE : VISAO_GERAL_FIXTURE,
        );
      }
      if (url.pathname.endsWith('/metas/configuracao')) {
        return jsonResponse({
          editor: true,
          codigo_comercial: null,
          vigencias: [],
          aliases: [],
          datas: [],
          seguradoras: [],
          pessoas: [],
        });
      }
      if (url.pathname.endsWith('/justos/renda/titulares')) {
        return jsonResponse([
          { id: 'u-com-1', nome: 'Bruno Comercial', codigo_comercial: 'C01', ativo: true },
        ]);
      }
      if (url.pathname.endsWith('/justos/renda')) {
        tentativasJustos += 1;
        if (tentativasJustos === 1) return new Response(null, { status: 500 });
        return jsonResponse(JUSTOS_CONSULTA_FIXTURE);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const bradescoCard = await screen.findByRole('article', { name: 'Bradesco' });
    const justosCard = screen.getByRole('article', { name: 'Justos' });

    expect(await within(bradescoCard).findByText('R$ 480.000')).toBeInTheDocument();
    expect(
      await within(justosCard).findByText('Não foi possível carregar os dados da Justos.'),
    ).toBeInTheDocument();

    fireEvent.click(within(justosCard).getByRole('button', { name: 'Tentar novamente' }));
    expect(await within(justosCard).findByText('R$ 140.000,00')).toBeInTheDocument();
  });

  it('mostra Sem dados nos dois cartões quando não há produção importada', async () => {
    window.history.replaceState(null, '', '/producao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_VAZIAS);
      if (url.pathname.endsWith('/metas/configuracao')) {
        return jsonResponse({
          editor: true,
          codigo_comercial: null,
          vigencias: [],
          aliases: [],
          datas: [],
          seguradoras: [],
          pessoas: [],
        });
      }
      if (url.pathname.endsWith('/justos/renda/titulares')) return jsonResponse([]);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const bradescoCard = await screen.findByRole('article', { name: 'Bradesco' });
    const justosCard = screen.getByRole('article', { name: 'Justos' });

    expect(await within(bradescoCard).findByText('Sem dados')).toBeInTheDocument();
    expect(within(bradescoCard).getAllByText('—')).toHaveLength(2);
    expect(within(bradescoCard).getByText('Sem atualização registrada')).toBeInTheDocument();

    expect(await within(justosCard).findByText('Sem dados')).toBeInTheDocument();
    expect(within(justosCard).getAllByText('—')).toHaveLength(2);
    expect(within(justosCard).getByText('Nenhuma coleta realizada')).toBeInTheDocument();
  });

  it('papel sem acesso à Justos recebe Sem acesso no cartão dela mantendo Bradesco acessível; corretor vai para /portal', async () => {
    window.history.replaceState(null, '', '/producao');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/visao-geral')) {
        return jsonResponse(
          url.searchParams.get('periodo') === 'ano' ? VISAO_ANO_FIXTURE : VISAO_GERAL_FIXTURE,
        );
      }
      if (url.pathname.endsWith('/metas/configuracao')) {
        return jsonResponse({ detail: 'Sem permissão' }, 403);
      }
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);

    const bradescoCard = await screen.findByRole('article', { name: 'Bradesco' });
    const justosCard = screen.getByRole('article', { name: 'Justos' });

    expect(await within(bradescoCard).findByText('R$ 480.000')).toBeInTheDocument();
    expect(within(bradescoCard).getByRole('link', { name: /Abrir Bradesco/i })).toBeInTheDocument();

    expect(await within(justosCard).findByText('Sem acesso')).toBeInTheDocument();
    expect(
      within(justosCard).getByText(/não tem acesso aos dados de produção da Justos/i),
    ).toBeInTheDocument();
    expect(within(justosCard).queryByRole('link', { name: /Abrir Justos/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Abrir Ezze/i })).not.toBeInTheDocument();
    unmount();

    // Corretor externo é redirecionado para /portal
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/producao');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-corretor-1',
          nome: 'Corretor Teste',
          email: 'corretor@exemplo.test',
          papel: 'corretor',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await waitFor(() => {
      expect(window.location.pathname).toBe('/portal');
    });
  });

  it('cabeçalho do Bradesco traz Trocar seguradora, menu ativo e remove Justos do menu do Bradesco', async () => {
    window.history.replaceState(null, '', '/producao/bradesco');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), window.location.origin);
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
      if (url.pathname.endsWith('/producao/visao-geral')) return jsonResponse(VISAO_GERAL_FIXTURE);
      if (url.pathname.endsWith('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
      if (url.pathname.endsWith('/metas/configuracao')) return jsonResponse({ detail: 'Sem acesso' }, 403);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Visão geral da produção' }),
    ).toBeInTheDocument();
    expect(document.title).toBe('Produção · Bradesco · Visão geral · CRM Schmid');
    expect(screen.getByRole('link', { name: 'Produção', current: 'page' })).toBeInTheDocument();

    const subnav = screen.getByRole('navigation', { name: 'Navegação do Bradesco' });
    expect(within(subnav).queryByRole('link', { name: /Justos/i })).not.toBeInTheDocument();
    expect(within(subnav).getByRole('link', { name: 'Visão geral' })).toHaveAttribute(
      'aria-current',
      'page',
    );

    const trocarLink = screen.getByRole('link', { name: /Trocar seguradora/i });
    expect(trocarLink).toHaveAttribute('href', '/producao');

    fireEvent.click(trocarLink);
    expect(await screen.findByRole('heading', { name: 'Produção' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/producao');
  });
});

describe('Redirecionamento dos endereços antigos de Produção', () => {
  afterEach(() => {
    clearQueryCache();
    vi.restoreAllMocks();
  });

  it.each([
    [
      '/producao?periodo=mes&produto=auto#grafico',
      '/producao/bradesco',
      '?periodo=mes&produto=auto',
      '#grafico',
      'Visão geral da produção',
    ],
    [
      '/producao/?periodo=ano#topo',
      '/producao/bradesco',
      '?periodo=ano',
      '#topo',
      'Visão geral da produção',
    ],
    [
      '/producao/corretoras?periodo=mes&ordem=nome%3Aasc#lista',
      '/producao/bradesco/corretoras',
      '?periodo=mes&ordem=nome%3Aasc',
      '#lista',
      'Corretoras na produção',
    ],
    [
      '/producao/corretoras/corr-alpha?competencia_pa=2026-10-01#parcelas',
      '/producao/bradesco/corretoras/corr-alpha',
      '?competencia_pa=2026-10-01',
      '#parcelas',
      'Alpha Corretora Fictícia Ltda',
    ],
    [
      '/producao/regioes?divisao=intermediaria#mapa',
      '/producao/bradesco/regioes',
      '?divisao=intermediaria',
      '#mapa',
      'Regiões do Espírito Santo',
    ],
    [
      '/producao/comparativo?modo=ano_cheio#tabela',
      '/producao/bradesco/comparativo',
      '?modo=ano_cheio',
      '#tabela',
      'Comparativo 2025 × 2026',
    ],
    [
      '/producao/importar?aba=1#envio',
      '/producao/bradesco/importar',
      '?aba=1',
      '#envio',
      'Importar arquivos de produção',
    ],
    [
      '/producao/historico?fonte=mapa_pdf#p2',
      '/producao/bradesco/historico',
      '?fonte=mapa_pdf',
      '#p2',
      'Histórico de importações',
    ],
    [
      '/producao/nao-vinculados?busca=vix#lista',
      '/producao/bradesco/nao-vinculados',
      '?busca=vix',
      '#lista',
      'Não vinculados e de-paras',
    ],
    [
      '/nao-vinculados?busca=vix#lista',
      '/producao/bradesco/nao-vinculados',
      '?busca=vix',
      '#lista',
      'Não vinculados e de-paras',
    ],
    [
      '/producao/ramos-internos?a=1#ramos',
      '/producao/bradesco/ramos-internos',
      '?a=1',
      '#ramos',
      'Ramos internos',
    ],
    [
      '/ramos-internos?a=1#ramos',
      '/producao/bradesco/ramos-internos',
      '?a=1',
      '#ramos',
      'Ramos internos',
    ],
  ])(
    'redireciona %s -> %s%s%s',
    async (origem, destinoPath, expectedSearch, expectedHash, headingName) => {
      window.history.replaceState(null, '', origem);

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = new URL(String(input), window.location.origin);
        if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
        if (url.pathname.endsWith('/producao/referencias')) return jsonResponse(REFERENCIAS_ATIVAS);
        if (url.pathname.endsWith('/producao/visao-geral')) return jsonResponse(VISAO_GERAL_FIXTURE);
        if (url.pathname.endsWith('/producao/evolucao')) return jsonResponse(EVOLUCAO_FIXTURE);
        if (url.pathname.endsWith('/producao/corretoras')) {
          return jsonResponse(CORRETORAS_PRODUCAO_FIXTURE);
        }
        if (url.pathname.endsWith('/producao/corretoras/corr-alpha')) {
          return jsonResponse(FICHA_CORRETORA_FIXTURE);
        }
        if (url.pathname.endsWith('/producao/corretoras/corr-alpha/parcelas/consulta')) {
          return jsonResponse(PARCELAS_FIXTURE);
        }
        if (url.pathname.endsWith('/producao/regioes')) {
          return jsonResponse({
            referencia: '2026-11-25',
            periodo: 'mes',
            divisao: 'intermediaria',
            escopo: 'grupo',
            produto: null,
            responsavel_id: null,
            responsaveis: [],
            kpis: {
              total: null,
              cresc_total: null,
              cobertura_cresc: { com_base: 0, total: 0 },
              variacao_mes_anterior: null,
              regiao_lider: null,
            },
            regioes: [],
            corretores: [],
            fora_es: { realizado: 0, n_corretores: 0 },
            sem_localizacao: {
              sem_municipio: 0,
              nao_vinculado: 0,
              n_corretores: 0,
              cidades_nao_reconhecidas: [],
            },
            diferenca_nao_discriminada: null,
          });
        }
        if (url.pathname.endsWith('/producao/comparativo')) return jsonResponse(COMPARATIVO_FIXTURE);
        if (url.pathname.endsWith('/producao/coletas/ultima')) return jsonResponse(null);
        if (url.pathname.endsWith('/producao/importacoes')) return jsonResponse(HISTORICO_FIXTURE);
        if (url.pathname.endsWith('/producao/nao-vinculados')) {
          return jsonResponse(NAO_VINCULADOS_FIXTURE);
        }
        if (url.pathname.endsWith('/producao/vinculos')) return jsonResponse(VINCULOS_FIXTURE);
        if (url.pathname.endsWith('/producao/ramos-internos')) {
          return jsonResponse(RAMOS_INTERNOS_FIXTURE);
        }
        if (url.pathname.endsWith('/corretores')) {
          return jsonResponse({ itens: [], total: 0, por_etapa: {} });
        }
        return new Response(null, { status: 404 });
      });

      render(<App />);

      expect(
        await screen.findByRole('heading', { name: headingName }, { timeout: 10000 }),
      ).toBeInTheDocument();
      expect(window.location.pathname).toBe(destinoPath);
      expect(window.location.search).toBe(expectedSearch);
      expect(window.location.hash).toBe(expectedHash);
    },
  );
});
