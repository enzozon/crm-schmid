import { type ReactNode, useCallback, useEffect, useId, useMemo, useState } from 'react';
import { format, type ECElementEvent, type EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  getEvolucaoProducao,
  getReferenciasProducao,
  getVisaoGeralProducao,
  type EvolucaoProducao,
  type ProdutoProducao,
  type ReferenciasProducao,
  type VisaoGeralProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconBarChart, IconTrendingUp, IconWarning } from '../../components/Icons';
import { EChart } from '../../components/producao/EChart';
import { formatarNomeCorretora, NomeCorretora } from '../../components/producao/NomeCorretora';
import { usePeriodoProducaoUrl } from '../../components/producao/periodoProducao';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { RitmoMetaCard } from '../../components/producao/RitmoMetaCard';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import {
  listarReferenciasPel,
  SeletorReferencia,
} from '../../components/producao/SeletorReferencia';
import {
  buildAxisStyle,
  buildTooltipStyle,
  getChartPalette,
} from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { formatarData } from '../../utils/documentos';
import {
  formatarCompetencia,
  formatarCurto,
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  podeImportarProducao,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';

// O backend manda o nome do ícone ('trofeu', 'grafico'); nunca renderizar o texto.
const INSIGHT_ICONE: Record<string, ReactNode> = {
  trofeu: IconTrendingUp,
  grafico: IconBarChart,
};

export function ProducaoVisaoGeralPage() {
  useDocumentTitle('Produção · Bradesco · Visão geral');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canImport = podeImportarProducao(user?.papel);

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [refsLoaded, setRefsLoaded] = useState(false);
  const [refsError, setRefsError] = useState<string | null>(null);

  const [periodo, setPeriodo] = usePeriodoProducaoUrl();
  const [produto, setProduto] = useState<ProdutoProducao | ''>('');
  const [competenciaPa, setCompetenciaPa] = useState<string>('');
  const [referenciaEscolhida, setReferenciaEscolhida] = useState<string>('');
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [rankTop, setRankTop] = useState<15 | 30>(15);
  const [reloadKey, setReloadKey] = useState(0);

  const [visao, setVisao] = useState<VisaoGeralProducao | null>(null);
  const [evolucao, setEvolucao] = useState<EvolucaoProducao | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const compSelectId = useId();
  const refSelectId = useId();
  const buscaInputId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const trimmed = buscaInput.trim();
    if (trimmed === buscaAplicada) return;
    const timer = window.setTimeout(() => {
      setBuscaAplicada(trimmed);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [buscaInput, buscaAplicada]);

  // Carrega referências ativas
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getReferenciasProducao(controller.signal)
      .then((data) => {
        if (!active) return;
        setReferencias(data);
        setRefsError(null);
        const ultimaComp = data.premio[0]?.competencia ?? '';
        setCompetenciaPa((prev) => prev || ultimaComp);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setRefsError('Não foi possível carregar as referências da produção.');
      })
      .finally(() => {
        if (!active) return;
        setRefsLoaded(true);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadKey, handleUnauthorized]);

  const temSnapshot = Boolean(
    referencias && (referencias.atual !== null || referencias.premio.length > 0),
  );
  const referenciasPel = useMemo(() => listarReferenciasPel(referencias), [referencias]);
  const referenciaAtiva = referenciasPel.includes(referenciaEscolhida)
    ? referenciaEscolhida
    : referencias?.atual?.referencia;
  const competenciaPadrao = referencias?.premio[0]?.competencia ?? '';

  const requestKey = temSnapshot
    ? JSON.stringify({
        referenciaAtiva,
        periodo,
        produto,
        competenciaPa,
        buscaAplicada,
        reloadKey,
      })
    : null;

  const loadingDados = !refsLoaded || (temSnapshot && settledKey !== requestKey);

  // Carrega Visão Geral + Evolução em paralelo
  useEffect(() => {
    if (!refsLoaded || !temSnapshot || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    Promise.all([
      getVisaoGeralProducao(
        {
          referencia: referenciaAtiva,
          periodo,
          produto: produto || undefined,
          competencia_pa: competenciaPa || undefined,
          busca: buscaAplicada || undefined,
        },
        controller.signal,
      ),
      getEvolucaoProducao(
        {
          produto: produto || undefined,
        },
        controller.signal,
      ),
    ])
      .then(([visaoData, evolucaoData]) => {
        if (!active) return;
        setVisao(visaoData);
        setEvolucao(evolucaoData);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar os dados da visão geral.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [
    refsLoaded,
    temSnapshot,
    requestKey,
    referenciaAtiva,
    periodo,
    produto,
    competenciaPa,
    buscaAplicada,
    handleUnauthorized,
  ]);

  const openFicha = useCallback(
    (corretorId: string | null) => {
      if (!corretorId) return;
      navigate(`/producao/bradesco/corretoras/${encodeURIComponent(corretorId)}`);
    },
    [navigate],
  );

  const toggleProdutoCrossFilter = useCallback((prod: ProdutoProducao) => {
    setProduto((prev) => (prev === prod ? '' : prod));
  }, []);

  const clearFilters = useCallback(() => {
    setProduto('');
    setBuscaInput('');
    setBuscaAplicada('');
    setCompetenciaPa(competenciaPadrao);
  }, [competenciaPadrao]);

  const hasActiveFilters = Boolean(
    produto || buscaAplicada || (competenciaPa && competenciaPa !== competenciaPadrao),
  );

  // Dados derivados para gráficos
  const nomeBradescoPorChave = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of visao?.ranking ?? []) {
      if (!item.nome_bradesco) continue;
      if (item.corretor_id) map.set(item.corretor_id, item.nome_bradesco);
      map.set(item.chave_origem, item.nome_bradesco);
    }
    return map;
  }, [visao]);

  const rankingRecorte = useMemo(() => {
    if (!visao || !visao.tem_pel) return [];
    return visao.ranking.slice(0, rankTop).reverse();
  }, [visao, rankTop]);

  const palette = getChartPalette();

  const rankingOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const prods = produto ? PRODUTOS_LISTA.filter((p) => p.codigo === produto) : PRODUTOS_LISTA;
    const colorMap: Record<ProdutoProducao, string> = {
      auto: palette.auto,
      residencial: palette.residencial,
      demais_re: palette.demaisRe,
    };

    return {
      animationDuration: 300,
      grid: { left: 8, right: 80, top: 8, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      yAxis: {
        type: 'category',
        data: rankingRecorte.map((item) => formatarNomeCorretora(item.nome, item.nome_bradesco)),
        ...axis,
        axisLabel: { ...axis.axisLabel, width: 190, overflow: 'truncate' },
      },
      series: prods.map((p, idx) => ({
        name: p.label,
        type: 'bar',
        stack: 'pel',
        barMaxWidth: 16,
        data: rankingRecorte.map((item) => item[p.codigo]),
        itemStyle: {
          color: colorMap[p.codigo],
          borderColor: palette.surface,
          borderWidth: 1,
          borderRadius: idx === prods.length - 1 ? [0, 4, 4, 0] : 0,
        },
        label:
          idx === prods.length - 1
            ? {
                show: true,
                position: 'right',
                color: palette.fg2,
                fontSize: 11,
                formatter: (q: { dataIndex: number }) =>
                  formatarCurto(rankingRecorte[q.dataIndex]?.total),
              }
            : undefined,
      })),
    };
  }, [palette, produto, rankingRecorte]);

  const mixOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const itens = (visao?.mix ?? []).slice().reverse();
    const colorMap: Record<ProdutoProducao, string> = {
      auto: palette.auto,
      residencial: palette.residencial,
      demais_re: palette.demaisRe,
    };

    return {
      animationDuration: 300,
      grid: { left: 8, right: 112, top: 8, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: { type: 'value', show: false },
      yAxis: {
        type: 'category',
        data: itens.map((item) => PRODUTO_LABEL[item.produto]),
        ...axis,
        axisLine: { show: false },
        axisLabel: { ...axis.axisLabel, color: palette.fg2 },
      },
      series: [
        {
          type: 'bar',
          barWidth: 20,
          data: itens.map((item) => ({
            value: item.valor,
            produtoCodigo: item.produto,
            itemStyle: {
              color: colorMap[item.produto],
              borderRadius: [0, 4, 4, 0],
              opacity: !produto || produto === item.produto ? 1 : 0.32,
            },
          })),
          label: {
            show: true,
            position: 'right',
            color: palette.fg2,
            fontSize: 11.5,
            formatter: (q: { dataIndex: number }) => {
              const row = itens[q.dataIndex];
              if (!row) return '';
              return `${formatarPctPontos(row.pct)} · ${formatarCurto(row.valor)}`;
            },
          },
        },
      ],
    };
  }, [palette, visao, produto]);

  const evolucaoSerie = useMemo(() => evolucao?.serie ?? [], [evolucao]);

  const evolucaoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const showAuto = produto !== 'residencial' && produto !== 'demais_re';
    const showRe = produto !== 'auto';
    const series = [];

    if (showAuto) {
      series.push({
        name: 'Auto',
        type: 'bar',
        stack: 'pa',
        barWidth: '52%',
        data: evolucaoSerie.map((pt) => ({
          value: pt.auto,
          competencia: pt.competencia,
          itemStyle: {
            color: palette.auto,
            opacity: !competenciaPa || pt.competencia === competenciaPa ? 1 : 0.5,
            borderColor: palette.surface,
            borderWidth: 1,
            borderRadius: showRe ? 0 : [4, 4, 0, 0],
          },
        })),
      });
    }
    if (showRe) {
      series.push({
        name: 'RE',
        type: 'bar',
        stack: 'pa',
        barWidth: '52%',
        data: evolucaoSerie.map((pt) => ({
          value: pt.re,
          competencia: pt.competencia,
          itemStyle: {
            color: palette.demaisRe,
            opacity: !competenciaPa || pt.competencia === competenciaPa ? 1 : 0.5,
            borderColor: palette.surface,
            borderWidth: 1,
            borderRadius: [4, 4, 0, 0],
          },
        })),
        label: {
          show: true,
          position: 'top',
          color: palette.fg3,
          fontSize: 11,
          formatter: (q: { dataIndex: number }) => {
            const pt = evolucaoSerie[q.dataIndex];
            if (!pt) return '';
            const soma = (showAuto ? pt.auto : 0) + pt.re;
            return formatarCurto(soma);
          },
        },
      });
    }

    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 26, bottom: 6, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'category',
        data: evolucaoSerie.map((pt) => formatarCompetencia(pt.competencia)),
        ...axis,
      },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series,
    };
  }, [palette, evolucaoSerie, produto, competenciaPa]);

  const paretoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const pontos = visao?.pareto.pontos ?? [];
    return {
      animationDuration: 300,
      grid: { left: 8, right: 36, top: 18, bottom: 24, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        axisPointer: { type: 'line' },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const first = arr[0] as { dataIndex?: number } | undefined;
          const pt = first?.dataIndex !== undefined ? pontos[first.dataIndex] : undefined;
          if (!pt) return '';
          return `${pt.ordem}ª · ${format.encodeHTML(pt.nome)}<br>${formatarPctPontos(pt.acumulado_pct)} acumulado`;
        },
      },
      xAxis: {
        type: 'category',
        data: pontos.map((p) => p.ordem),
        ...axis,
        name: 'corretoras',
        nameLocation: 'middle',
        nameGap: 20,
        nameTextStyle: { color: palette.fg3, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => `${v}%` },
      },
      series: [
        {
          type: 'line',
          data: pontos.map((p) => p.acumulado_pct),
          showSymbol: false,
          lineStyle: { color: palette.gold, width: 2 },
          areaStyle: { color: 'rgba(232, 183, 52, 0.14)' },
          markLine: {
            symbol: 'none',
            silent: true,
            lineStyle: { color: palette.border, type: 'dashed' },
            label: { color: palette.fg3, formatter: '80%' },
            data: [{ yAxis: 80 }],
          },
        },
      ],
    };
  }, [palette, visao]);

  const heatmapLinhas = useMemo(() => (visao?.heatmap ?? []).slice(0, 20), [visao]);

  const heatmapOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const data: Array<[number, number, number | null]> = [];
    let maxVal = 1;
    heatmapLinhas.forEach((linha, y) => {
      PRODUTOS_LISTA.forEach((prod, x) => {
        const val = linha[prod.codigo];
        data.push([x, y, val]);
        if (val !== null && val > maxVal) maxVal = val;
      });
    });

    return {
      animationDuration: 300,
      grid: { left: 8, right: 12, top: 8, bottom: 48, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'item'),
        formatter: (params: unknown) => {
          const p = params as { value?: [number, number, number | null] };
          const val = p.value;
          if (!val) return '';
          const linha = heatmapLinhas[val[1]];
          const prod = PRODUTOS_LISTA[val[0]];
          if (!linha || !prod) return '';
          return `${format.encodeHTML(linha.nome)}<br>${prod.label}: <b>${formatarMoeda(val[2])}</b>`;
        },
      },
      xAxis: {
        type: 'category',
        data: PRODUTOS_LISTA.map((p) => p.label),
        ...axis,
      },
      yAxis: {
        type: 'category',
        data: heatmapLinhas.map((l) => l.nome),
        inverse: true,
        ...axis,
        axisLabel: { ...axis.axisLabel, width: 185, overflow: 'truncate' },
      },
      visualMap: {
        min: 0,
        max: maxVal,
        calculable: false,
        orient: 'horizontal',
        left: 'center',
        bottom: 0,
        itemHeight: 140,
        textStyle: { color: palette.fg3, fontSize: 11 },
        inRange: { color: ['#1f2a3a', '#1b4f8f', '#338ced', '#9dc8f7'] },
        formatter: (v: number) => formatarEixoCurto(v),
      },
      series: [
        {
          type: 'heatmap',
          data,
          itemStyle: { borderColor: palette.surface, borderWidth: 2, borderRadius: 3 },
          label: {
            show: true,
            color: '#fbfcfb',
            fontSize: 10.5,
            formatter: (params: { value?: [number, number, number | null] }) => {
              const v = params.value?.[2];
              return v ? formatarEixoCurto(v) : '';
            },
          },
          emphasis: { itemStyle: { borderColor: palette.gold, borderWidth: 2 } },
        },
      ],
    };
  }, [palette, heatmapLinhas]);

  const treemapOption = useMemo<EChartsCoreOption>(() => {
    const colorMap: Record<ProdutoProducao, string> = {
      auto: palette.auto,
      residencial: palette.residencial,
      demais_re: palette.demaisRe,
    };

    const data = (visao?.treemap ?? [])
      .filter((grupo) => grupo.itens.length > 0)
      .map((grupo) => ({
        name: PRODUTO_LABEL[grupo.produto],
        itemStyle: { color: colorMap[grupo.produto] },
        children: grupo.itens.map((item) => ({
          name: item.nome,
          corretorId: item.corretor_id,
          value: item.valor,
        })),
      }));

    return {
      animationDuration: 300,
      tooltip: {
        ...buildTooltipStyle(palette, 'item'),
        formatter: (params: unknown) => {
          const p = params as {
            name?: string;
            value?: number;
            treePathInfo?: Array<{ name?: string }>;
          };
          const trail = (p.treePathInfo ?? [])
            .map((x) => (x.name ? format.encodeHTML(x.name) : ''))
            .filter(Boolean)
            .join(' › ');
          return `${trail || format.encodeHTML(p.name ?? '')}<br><b>${formatarMoeda(p.value)}</b>`;
        },
      },
      series: [
        {
          type: 'treemap',
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          width: '100%',
          height: '100%',
          top: 0,
          left: 0,
          data,
          levels: [
            { itemStyle: { borderColor: palette.surface, borderWidth: 3, gapWidth: 3 } },
            {
              colorSaturation: [0.35, 0.6],
              itemStyle: { borderColor: palette.surface, borderWidth: 1, gapWidth: 1 },
            },
          ],
          upperLabel: { show: true, height: 20, color: '#fbfcfb', fontWeight: 700 },
          label: {
            color: '#fbfcfb',
            fontSize: 11,
            formatter: (p: { name?: string }) => {
              const nm = p.name ?? '';
              return nm.length > 22 ? `${nm.slice(0, 21)}…` : nm;
            },
          },
        },
      ],
    };
  }, [palette, visao]);

  const handleRankingClick = useCallback(
    (params: ECElementEvent) => {
      const idx = params.dataIndex;
      if (typeof idx === 'number') {
        openFicha(rankingRecorte[idx]?.corretor_id ?? null);
      }
    },
    [rankingRecorte, openFicha],
  );

  const handleMixClick = useCallback(
    (params: ECElementEvent) => {
      const data = params.data as { produtoCodigo?: ProdutoProducao } | undefined;
      if (data?.produtoCodigo) {
        toggleProdutoCrossFilter(data.produtoCodigo);
      }
    },
    [toggleProdutoCrossFilter],
  );

  const handleEvolucaoClick = useCallback(
    (params: ECElementEvent) => {
      const idx = params.dataIndex;
      if (typeof idx === 'number') {
        const comp = evolucaoSerie[idx]?.competencia;
        if (comp) setCompetenciaPa(comp);
      }
    },
    [evolucaoSerie],
  );

  const handleHeatmapClick = useCallback(
    (params: ECElementEvent) => {
      const val = params.value as [number, number, number | null] | undefined;
      if (val && typeof val[1] === 'number') {
        openFicha(heatmapLinhas[val[1]]?.corretor_id ?? null);
      }
    },
    [heatmapLinhas, openFicha],
  );

  const handleTreemapClick = useCallback(
    (params: ECElementEvent) => {
      const data = params.data as { corretorId?: string | null } | undefined;
      if (data?.corretorId) {
        openFicha(data.corretorId);
      }
    },
    [openFicha],
  );

  const atualizadoAte = visao?.atualizado_ate ?? referencias?.atual?.referencia ?? null;
  const isCarteira = visao?.escopo === 'carteira' || user?.papel === 'comercial';
  const perTexto = periodo === 'mes' ? 'no mês' : 'no ano';

  const carteiraSemCorretoras = Boolean(
    visao &&
      isCarteira &&
      !hasActiveFilters &&
      visao.kpis.corretoras_total === 0 &&
      visao.ranking.length === 0 &&
      !visao.tem_pa,
  );

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={refsLoaded ? atualizadoAte : undefined} />

      {refsError ? (
        <ProducaoErro mensagem={refsError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {loadingDados ? (
        <ProducaoSkeleton label="Carregando visão geral da produção…" />
      ) : !temSnapshot ? (
        <ProducaoVazio
          titulo="Nenhuma produção importada"
          descricao={
            canImport
              ? 'Importe o Mapa de Produção (PDF), a planilha BI (.xlsx) ou o relatório de Prêmio Aceito (.xls) para montar o painel.'
              : 'Aguarde a importação dos relatórios pelo gestor ou administrativo.'
          }
          mostrarCtaImportar={canImport}
        />
      ) : carteiraSemCorretoras ? (
        <ProducaoVazio
          titulo="Nenhuma corretora da sua carteira na produção"
          descricao="Ainda não há registros de produção vinculados às corretoras atribuídas à sua carteira nesta referência."
        />
      ) : visao ? (
        <>
          <section className="hero-banner" aria-labelledby="prod-visao-heading">
            <div className="hero-inner">
              <div>
                <div className="hero-eyebrow">
                  <span className="hero-eyebrow-dot" aria-hidden="true" />
                  <span>
                    Produção Bradesco · {isCarteira ? 'Sua carteira' : 'Assessoria completa'}
                  </span>
                </div>
                <h1 id="prod-visao-heading" className="hero-title">
                  Visão geral da produção
                </h1>
                <p className="hero-subtitle">
                  {visao.atualizado_ate
                    ? `Atualizado até ${formatarData(visao.atualizado_ate)}. `
                    : ''}
                  {isCarteira
                    ? 'Totais, percentuais e rankings consideram apenas as corretoras da sua carteira.'
                    : 'Consolidado do grupo com prioridade ao Mapa de Produção oficial e complemento do BI.'}
                </p>
              </div>

              <div className="prod-hero-stats">
                <div className="prod-hero-stat">
                  <b>{formatarInteiro(visao.kpis.corretoras_total)}</b>
                  <span>{isCarteira ? 'corretoras na carteira' : 'corretoras no painel'}</span>
                </div>
                <div className="prod-hero-stat">
                  <b>{formatarInteiro(visao.kpis.total_competencias_pa)}</b>
                  <span>meses de prêmio aceito</span>
                </div>
                <div className="prod-hero-stat">
                  <b>{formatarInteiro(visao.kpis.total_parcelas_pa)}</b>
                  <span>parcelas aceitas</span>
                </div>
              </div>
            </div>
          </section>

          <div className="prod-filters" role="region" aria-label="Filtros da produção">
            <div className="prod-filters-row">
              <div className="seg-control" role="group" aria-label="Período">
                <button
                  type="button"
                  className="seg-btn"
                  aria-pressed={periodo === 'mes'}
                  onClick={() => setPeriodo('mes')}
                >
                  Mês
                </button>
                <button
                  type="button"
                  className="seg-btn"
                  aria-pressed={periodo === 'ano'}
                  onClick={() => setPeriodo('ano')}
                >
                  Acumulado do ano
                </button>
              </div>

              <div className="seg-control" role="group" aria-label="Produto">
                <button
                  type="button"
                  className="seg-btn"
                  aria-pressed={produto === ''}
                  onClick={() => setProduto('')}
                >
                  Todos
                </button>
                {PRODUTOS_LISTA.map((p) => (
                  <button
                    key={p.codigo}
                    type="button"
                    className="seg-btn"
                    aria-pressed={produto === p.codigo}
                    onClick={() => setProduto(p.codigo)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              <SeletorReferencia
                id={refSelectId}
                referencias={referenciasPel}
                valor={referenciaAtiva ?? ''}
                onChange={setReferenciaEscolhida}
              />

              <div>
                <label htmlFor={compSelectId} className="sr-only">
                  Competência do prêmio aceito
                </label>
                <select
                  id={compSelectId}
                  aria-label="Competência do prêmio aceito"
                  className="select prod-select"
                  value={competenciaPa}
                  disabled={!referencias?.premio.length}
                  onChange={(e) => setCompetenciaPa(e.target.value)}
                >
                  {referencias?.premio.length ? (
                    referencias.premio.map((item) => (
                      <option key={item.competencia} value={item.competencia}>
                        Prêmio aceito · {formatarCompetencia(item.competencia)}
                      </option>
                    ))
                  ) : (
                    <option value="">Sem prêmio aceito</option>
                  )}
                </select>
              </div>

              <label htmlFor={buscaInputId} className="sr-only">
                Buscar corretora
              </label>
              <input
                id={buscaInputId}
                type="search"
                className="input prod-search-input"
                placeholder="Nome, fantasia ou nome no Bradesco"
                aria-label="Buscar corretora"
                value={buscaInput}
                onChange={(e) => setBuscaInput(e.target.value)}
              />
            </div>

            {hasActiveFilters ? (
              <div className="prod-chips" aria-label="Filtros ativos">
                {produto ? (
                  <span className="filter-chip">
                    <span>Produto: {PRODUTO_LABEL[produto]}</span>
                    <button
                      type="button"
                      className="filter-chip-remove"
                      aria-label={`Remover filtro Produto: ${PRODUTO_LABEL[produto]}`}
                      onClick={() => setProduto('')}
                    >
                      ×
                    </button>
                  </span>
                ) : null}
                {buscaAplicada ? (
                  <span className="filter-chip">
                    <span>Corretora: {buscaAplicada}</span>
                    <button
                      type="button"
                      className="filter-chip-remove"
                      aria-label="Remover filtro Corretora"
                      onClick={() => {
                        setBuscaInput('');
                        setBuscaAplicada('');
                      }}
                    >
                      ×
                    </button>
                  </span>
                ) : null}
                {competenciaPa && competenciaPa !== competenciaPadrao ? (
                  <span className="filter-chip">
                    <span>Competência: {formatarCompetencia(competenciaPa)}</span>
                    <button
                      type="button"
                      className="filter-chip-remove"
                      aria-label="Remover filtro Competência"
                      onClick={() => setCompetenciaPa(competenciaPadrao)}
                    >
                      ×
                    </button>
                  </span>
                ) : null}
                <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
                  Limpar filtros
                </button>
              </div>
            ) : null}
          </div>

          {!visao.tem_pel && visao.tem_pa ? (
            <div className="alert alert-warn" role="status" style={{ marginBottom: '16px' }}>
              {IconWarning}
              <span>
                Produção (Mapa/BI) não importada para esta data. Evolução e parcelas de prêmio
                aceito seguem disponíveis; métricas de PEL aparecem indisponíveis.
              </span>
            </div>
          ) : null}

          <section className="kpi-grid" aria-label="Indicadores principais">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                <span>Produção {perTexto} · PEL líquido</span>
                {visao.kpis.realizado?.fonte === 'bi_xlsx' ? (
                  <span className="bi-tag" title="Valor complementado pela planilha BI">
                    BI
                  </span>
                ) : null}
              </div>
              <div className="kpi-value">
                {visao.tem_pel && visao.kpis.realizado
                  ? formatarCurto(visao.kpis.realizado.valor)
                  : '—'}
              </div>
              <div className="kpi-sub">
                {visao.tem_pel
                  ? `${visao.atualizado_ate ? `Atualizado até ${formatarData(visao.atualizado_ate)}` : 'Snapshot ativo'}${produto ? ` · ${PRODUTO_LABEL[produto]}` : ''}`
                  : 'Mapa/BI não importado'}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>
                  {isCarteira ? '% do objetivo (sua carteira)' : '% do objetivo do grupo'}
                </span>
                {visao.kpis.pct_real_obj?.fonte === 'bi_xlsx' ? (
                  <span className="bi-tag" title="Valor complementado pela planilha BI">
                    BI
                  </span>
                ) : null}
              </div>
              <div className="kpi-value">
                {visao.tem_pel && visao.kpis.pct_real_obj
                  ? formatarPctPontos(visao.kpis.pct_real_obj.valor)
                  : '—'}
              </div>
              <div className="kpi-progress" aria-hidden="true">
                <span
                  className="kpi-progress-fill"
                  style={{
                    width: `${
                      visao.tem_pel && visao.kpis.pct_real_obj
                        ? Math.max(0, Math.min(100, visao.kpis.pct_real_obj.valor))
                        : 0
                    }%`,
                  }}
                />
              </div>
              <div className="kpi-sub">
                {visao.tem_pel && visao.kpis.objetivo
                  ? `Objetivo: ${formatarCurto(visao.kpis.objetivo.valor)}`
                  : 'Publicado pela fonte'}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Itens {perTexto}</span>
                {visao.kpis.itens?.fonte === 'bi_xlsx' ? (
                  <span className="bi-tag" title="Valor complementado pela planilha BI">
                    BI
                  </span>
                ) : null}
              </div>
              <div className="kpi-value">
                {visao.tem_pel && visao.kpis.itens
                  ? formatarInteiro(visao.kpis.itens.valor)
                  : '—'}
              </div>
              <div className="kpi-sub">
                {visao.tem_pel && visao.kpis.ticket_medio !== null
                  ? `Ticket médio ${formatarCurto(visao.kpis.ticket_medio)}`
                  : '—'}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Corretoras produzindo</span>
              </div>
              <div className="kpi-value">
                {visao.tem_pel ? (
                  <>
                    {formatarInteiro(visao.kpis.corretoras_ativas)}
                    <span
                      style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-muted)' }}
                    >
                      {' '}
                      / {formatarInteiro(visao.kpis.corretoras_total)}
                    </span>
                  </>
                ) : (
                  '—'
                )}
              </div>
              <div className="kpi-sub">
                {visao.tem_pel ? (
                  visao.kpis.corretoras_negativas > 0 ? (
                    <span className="val-down">
                      ▼ {visao.kpis.corretoras_negativas} com produção negativa
                    </span>
                  ) : (
                    'Nenhuma com produção negativa'
                  )
                ) : (
                  '—'
                )}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>
                  Prêmio aceito · {visao.competencia_pa ? formatarCompetencia(visao.competencia_pa) : '—'}
                </span>
              </div>
              <div className="kpi-value">
                {visao.tem_pa && visao.kpis.premio_aceito !== null
                  ? formatarCurto(visao.kpis.premio_aceito)
                  : '—'}
              </div>
              <div className="kpi-sub">
                {visao.tem_pa &&
                visao.kpis.premio_aceito_variacao_pct !== null &&
                visao.kpis.premio_aceito_anterior_competencia ? (
                  <span
                    className={
                      visao.kpis.premio_aceito_variacao_pct >= 0 ? 'val-up' : 'val-down'
                    }
                  >
                    {visao.kpis.premio_aceito_variacao_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(Math.abs(visao.kpis.premio_aceito_variacao_pct))} contra{' '}
                    {formatarCompetencia(visao.kpis.premio_aceito_anterior_competencia)}
                  </span>
                ) : visao.tem_pa ? (
                  `${visao.kpis.total_competencias_pa} competência(s)`
                ) : (
                  'Sem prêmio aceito'
                )}
              </div>
            </article>
          </section>

          <RitmoMetaCard ritmo={visao.ritmo_meta} />

          <div className="prod-grid">
            <section className="chart-card col-7">
              <div className="chart-card-head">
                <div>
                  <h2 className="chart-card-title">Ranking de corretoras</h2>
                  <p className="chart-card-sub">
                    Produção PEL {periodo === 'mes' ? 'do mês' : 'acumulada no ano'}
                    {produto ? ` · ${PRODUTO_LABEL[produto]}` : ', por produto'}
                  </p>
                </div>
                <div className="seg-control" role="group" aria-label="Tamanho do ranking">
                  <button
                    type="button"
                    className="seg-btn"
                    aria-pressed={rankTop === 15}
                    onClick={() => setRankTop(15)}
                  >
                    Top 15
                  </button>
                  <button
                    type="button"
                    className="seg-btn"
                    aria-pressed={rankTop === 30}
                    onClick={() => setRankTop(30)}
                  >
                    Top 30
                  </button>
                </div>
              </div>

              {visao.tem_pel && rankingRecorte.length > 0 ? (
                <>
                  <div className="chart-legend">
                    {PRODUTOS_LISTA.map((p) => (
                      <span key={p.codigo} className="chart-legend-item">
                        <span
                          className="chart-legend-swatch"
                          style={{ background: `var(${p.cssVar})` }}
                          aria-hidden="true"
                        />
                        <span>{p.label}</span>
                      </span>
                    ))}
                  </div>
                  <EChart
                    option={rankingOption}
                    ariaLabel="Gráfico de ranking de corretoras por produto"
                    height={Math.max(300, rankingRecorte.length * 26 + 44)}
                    onPointClick={handleRankingClick}
                  />
                  <p className="chart-note">
                    Clique em uma corretora vinculada para abrir a ficha.
                  </p>
                </>
              ) : (
                <div className="chart-placeholder">
                  {visao.tem_pel
                    ? 'Nenhuma corretora encontrada para os filtros aplicados.'
                    : 'Produção (Mapa/BI) não importada para esta data.'}
                </div>
              )}
            </section>

            <section className="chart-card col-5">
              <div>
                <h2 className="chart-card-title">Mix por produto</h2>
                <p className="chart-card-sub">Clique em um produto para filtrar o painel</p>
              </div>

              {visao.tem_pel && visao.mix.length > 0 ? (
                <>
                  <EChart
                    option={mixOption}
                    ariaLabel="Gráfico de mix de produção por produto"
                    className="chart-box-short"
                    height={210}
                    onPointClick={handleMixClick}
                  />
                  <div className="prod-chips" role="group" aria-label="Atalho de filtro por produto">
                    {visao.mix.map((item) => (
                      <button
                        key={item.produto}
                        type="button"
                        className="chip"
                        aria-pressed={produto === item.produto}
                        onClick={() => toggleProdutoCrossFilter(item.produto)}
                      >
                        <span>{PRODUTO_LABEL[item.produto]}</span>
                        <span className="chip-count">{formatarPctPontos(item.pct, 0)}</span>
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <div className="chart-placeholder">
                  Produção (Mapa/BI) indisponível para o mix.
                </div>
              )}

              <div>
                <h2 className="chart-card-title">Insights</h2>
                <p className="chart-card-sub">Calculados sobre as corretoras visíveis</p>
              </div>
              {visao.insights.length > 0 ? (
                <ul className="insights-list">
                  {visao.insights.slice(0, 5).map((ins) => (
                    <li key={ins.codigo} className="insights-item">
                      <span className="insights-badge" aria-hidden="true">
                        {INSIGHT_ICONE[ins.icone] ?? IconBarChart}
                      </span>
                      <span>{ins.texto}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="chart-note">Sem destaques para os filtros atuais.</p>
              )}
            </section>

            <section className="chart-card col-8">
              <div className="chart-card-head">
                <div>
                  <h2 className="chart-card-title">Evolução mensal · prêmio aceito</h2>
                  <p className="chart-card-sub">
                    Auto e RE empilhados por competência. Clique em um mês para selecionar.
                  </p>
                </div>
                <div className="chart-legend">
                  <span className="chart-legend-item">
                    <span
                      className="chart-legend-swatch"
                      style={{ background: 'var(--s-auto)' }}
                      aria-hidden="true"
                    />
                    <span>Auto</span>
                  </span>
                  <span className="chart-legend-item">
                    <span
                      className="chart-legend-swatch"
                      style={{ background: 'var(--s-dre)' }}
                      aria-hidden="true"
                    />
                    <span>RE</span>
                  </span>
                </div>
              </div>

              {visao.tem_pa && evolucaoSerie.length > 0 ? (
                <EChart
                  option={evolucaoOption}
                  ariaLabel="Gráfico de evolução mensal de prêmio aceito"
                  className="chart-box-short"
                  height={240}
                  onPointClick={handleEvolucaoClick}
                />
              ) : (
                <div className="chart-placeholder">
                  Sem relatórios de prêmio aceito importados para exibir a evolução mensal.
                </div>
              )}
            </section>

            <section className="chart-card col-4">
              <div>
                <h2 className="chart-card-title">Concentração (Pareto)</h2>
                <p className="chart-card-sub">
                  {visao.tem_pel && visao.pareto.total_positivas > 0
                    ? `${visao.pareto.n80} de ${visao.pareto.total_positivas} corretoras fazem 80% da produção`
                    : 'Concentração da produção positiva'}
                </p>
              </div>
              {visao.tem_pel && visao.pareto.pontos.length > 0 ? (
                <EChart
                  option={paretoOption}
                  ariaLabel="Gráfico de Pareto da concentração da produção"
                  className="chart-box-short"
                  height={240}
                />
              ) : (
                <div className="chart-placeholder">
                  {visao.tem_pel
                    ? 'Sem corretoras com produção positiva para o Pareto.'
                    : 'Produção (Mapa/BI) não importada para esta data.'}
                </div>
              )}
            </section>

            <section className="chart-card col-6">
              <div>
                <h2 className="chart-card-title">Mapa de calor · Top 20 × produto</h2>
                <p className="chart-card-sub">
                  Clique em uma célula vinculada para abrir a ficha da corretora.
                </p>
              </div>
              {visao.tem_pel && heatmapLinhas.length > 0 ? (
                <EChart
                  option={heatmapOption}
                  ariaLabel="Mapa de calor de corretoras por produto"
                  className="chart-box-tall"
                  height={380}
                  onPointClick={handleHeatmapClick}
                />
              ) : (
                <div className="chart-placeholder">
                  {visao.tem_pel
                    ? 'Sem dados suficientes para o mapa de calor.'
                    : 'Produção (Mapa/BI) não importada para esta data.'}
                </div>
              )}
            </section>

            <section className="chart-card col-6">
              <div>
                <h2 className="chart-card-title">Composição por produto e corretora</h2>
                <p className="chart-card-sub">
                  Área proporcional à produção. Clique para abrir a ficha.
                </p>
              </div>
              {visao.tem_pel && visao.treemap.some((g) => g.itens.length > 0) ? (
                <EChart
                  option={treemapOption}
                  ariaLabel="Treemap de composição por produto e corretora"
                  className="chart-box-tall"
                  height={380}
                  onPointClick={handleTreemapClick}
                />
              ) : (
                <div className="chart-placeholder">
                  {visao.tem_pel
                    ? 'Sem dados positivos para o treemap.'
                    : 'Produção (Mapa/BI) não importada para esta data.'}
                </div>
              )}
            </section>

            <section className="chart-card col-12">
              <div>
                <h2 className="chart-card-title">Pede atenção</h2>
                <p className="chart-card-sub">
                  Produção negativa no período e quedas de prêmio aceito (média de 3 meses &gt; R$
                  5 mil e atual &lt; 70%)
                </p>
              </div>

              {visao.alertas.length > 0 ? (
                <div className="table-scroll">
                  <table className="data-table">
                    <caption className="sr-only">Alertas de produção e prêmio aceito</caption>
                    <thead>
                      <tr>
                        <th scope="col">Corretora</th>
                        <th scope="col">Alerta</th>
                        <th scope="col" className="num-col">
                          Valor
                        </th>
                        <th scope="col">Detalhe</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visao.alertas.map((alerta) => {
                        const nomeBradesco =
                          ('nome_bradesco' in alerta && typeof alerta.nome_bradesco === 'string'
                            ? alerta.nome_bradesco
                            : null) ??
                          nomeBradescoPorChave.get(alerta.corretor_id ?? alerta.chave_origem) ??
                          null;
                        return (
                          <tr
                            key={`${alerta.chave_origem}-${alerta.tipo}`}
                            className={alerta.corretor_id ? 'clickable-row' : undefined}
                            onClick={() => openFicha(alerta.corretor_id)}
                          >
                            <td className="corretor-col">
                              {alerta.corretor_id ? (
                                <button
                                  type="button"
                                  className="corretor-link"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    openFicha(alerta.corretor_id);
                                  }}
                                >
                                  <NomeCorretora nome={alerta.nome} nomeBradesco={nomeBradesco} />
                                </button>
                              ) : (
                                <NomeCorretora nome={alerta.nome} nomeBradesco={nomeBradesco} />
                              )}
                            </td>
                            <td>
                              <span
                                className={
                                  alerta.severidade === 'bad'
                                    ? 'badge badge-error'
                                    : 'badge badge-warn'
                                }
                              >
                                {alerta.tipo === 'producao_negativa'
                                  ? 'Produção negativa'
                                  : 'Queda no prêmio aceito'}
                              </span>
                            </td>
                            <td className="num-col val-down">{formatarMoeda(alerta.valor)}</td>
                            <td>{alerta.detalhe}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="chart-note">Nada fora do normal para os filtros selecionados.</p>
              )}
            </section>
          </div>
        </>
      ) : null}
    </AppShell>
  );
}
