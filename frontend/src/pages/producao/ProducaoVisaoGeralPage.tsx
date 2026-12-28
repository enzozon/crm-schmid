import { MotionConfig } from 'motion/react';
import { type ReactNode, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { format, type ECElementEvent, type EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  getEvolucaoProducao,
  getReferenciasProducao,
  getVisaoGeralProducao,
  type EvolucaoProducao,
  type ProdutoProducao,
  type RankingCorretoraItem,
  type ReferenciasProducao,
  type VisaoGeralProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { BarraValor, type ItemBarra } from '../../components/comum/BarraValor';
import { Decisoes, type ItemDecisao } from '../../components/comum/Decisoes';
import { Folha } from '../../components/comum/Folha';
import { Numero } from '../../components/comum/Numero';
import { Sanfona, type ItemSanfona } from '../../components/comum/Sanfona';
import { IconBarChart, IconTrendingUp, IconWarning } from '../../components/Icons';
import { EChart } from '../../components/producao/EChart';
import { formatarNomeCorretora } from '../../components/producao/NomeCorretora';
import { usePeriodoProducaoUrl } from '../../components/producao/periodoProducao';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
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
import { useTheme } from '../../hooks/useTheme';
import { useRouter } from '../../router';
import { formatarData } from '../../utils/documentos';
import {
  formatarCompetencia,
  formatarCurto,
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarMoeda2,
  formatarPctPontos,
  podeImportarProducao,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';
import { VisaoGeralDetalhe } from './VisaoGeralDetalhe';
import { VisaoGeralRitmo } from './VisaoGeralRitmo';
import './visaoGeral.css';

const INSIGHT_ICONE: Record<string, ReactNode> = {
  trofeu: IconTrendingUp,
  grafico: IconBarChart,
};

const ESTADOS_SITUACAO = [
  { id: 'ok', rotulo: 'Em dia' },
  { id: 'ruim', rotulo: 'Com queda' },
  { id: 'espera', rotulo: 'Sem vínculo' },
] as const;

const LARGA_MQ = '(min-width: 1180px)';
const ESTREITA_MQ = '(max-width: 640px)';

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(
    () => (typeof window !== 'undefined' ? window.matchMedia?.(query).matches ?? false : false),
  );
  useEffect(() => {
    const mq = window.matchMedia?.(query);
    if (!mq) return;
    const onChange = () => setMatches(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [query]);
  return matches;
}

function mesIncompleto(iso: string | null | undefined): boolean {
  if (!iso) return false;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return false;
  const ultimoDia = new Date(Number(m[1]), Number(m[2]), 0).getDate();
  return Number(m[3]) < ultimoDia;
}

export function ProducaoVisaoGeralPage() {
  useDocumentTitle('Produção · Bradesco · Visão geral');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const { theme } = useTheme();
  const canImport = podeImportarProducao(user?.papel);
  const telaLarga = useMediaQuery(LARGA_MQ);
  const telaEstreita = useMediaQuery(ESTREITA_MQ);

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

  const [corretoraSelecionadaChave, setCorretoraSelecionadaChave] = useState<string | null>(null);
  const [sanfonaAberta, setSanfonaAberta] = useState<string | null>(null);
  const [filtrosMovelAbertos, setFiltrosMovelAbertos] = useState(false);
  const detalheRef = useRef<HTMLElement | null>(null);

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

  const selecionarCorretora = useCallback(
    (chaveOuId: string | null) => {
      if (!chaveOuId) return;
      setCorretoraSelecionadaChave(chaveOuId);
      if (telaLarga) {
        detalheRef.current?.focus({ preventScroll: true });
      }
    },
    [telaLarga],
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
  const qtdFiltrosAtivos =
    (produto ? 1 : 0) +
    (buscaAplicada ? 1 : 0) +
    (competenciaPa && competenciaPa !== competenciaPadrao ? 1 : 0);

  const nomeBradescoPorChave = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of visao?.ranking ?? []) {
      if (!item.nome_bradesco) continue;
      if (item.corretor_id) map.set(item.corretor_id, item.nome_bradesco);
      map.set(item.chave_origem, item.nome_bradesco);
    }
    return map;
  }, [visao]);

  const rankingPorChave = useMemo(() => {
    const map = new Map<string, RankingCorretoraItem>();
    for (const item of visao?.ranking ?? []) {
      if (item.corretor_id) map.set(item.corretor_id, item);
      map.set(item.chave_origem, item);
    }
    return map;
  }, [visao]);

  const corretoraDetalhe = useMemo<RankingCorretoraItem | null>(() => {
    if (!visao || !visao.tem_pel || visao.ranking.length === 0) return null;
    if (corretoraSelecionadaChave) {
      const encontrada = rankingPorChave.get(corretoraSelecionadaChave);
      if (encontrada) return encontrada;
    }
    if (!telaLarga) return null;
    const primeiroAlerta = visao.alertas[0];
    if (primeiroAlerta) {
      const doAlerta =
        rankingPorChave.get(primeiroAlerta.corretor_id ?? primeiroAlerta.chave_origem) ?? null;
      if (doAlerta) return doAlerta;
    }
    return visao.ranking[0] ?? null;
  }, [visao, corretoraSelecionadaChave, rankingPorChave, telaLarga]);

  const situacaoBarra = useMemo(() => {
    if (!visao || !visao.tem_pel) {
      return {
        itensBarra: [] as ItemBarra[],
        emDia: { qtd: 0, soma: 0 },
        comQueda: { qtd: 0, soma: 0 },
        semVinculo: { qtd: 0, soma: 0 },
      };
    }

    const alertasQueda = new Set(
      visao.alertas
        .filter((a) => a.tipo === 'queda_premio_aceito')
        .map((a) => a.corretor_id ?? a.chave_origem),
    );

    const emDia = { qtd: 0, soma: 0 };
    const comQueda = { qtd: 0, soma: 0 };
    const semVinculo = { qtd: 0, soma: 0 };
    const itensBarra: ItemBarra[] = [];

    for (const item of visao.ranking) {
      if (item.total <= 0) continue;
      const chave = item.corretor_id ?? item.chave_origem;
      const centavos = Math.round(item.total * 100);
      if (!item.vinculado) {
        semVinculo.qtd += 1;
        semVinculo.soma += item.total;
        itensBarra.push({
          id: item.chave_origem,
          nome: item.nome,
          estado: 'espera',
          valor: centavos,
          texto: formatarCurto(item.total),
        });
      } else if (alertasQueda.has(chave)) {
        comQueda.qtd += 1;
        comQueda.soma += item.total;
        itensBarra.push({
          id: chave,
          nome: item.nome,
          estado: 'ruim',
          valor: centavos,
          texto: formatarCurto(item.total),
        });
      } else {
        emDia.qtd += 1;
        emDia.soma += item.total;
        itensBarra.push({
          id: chave,
          nome: item.nome,
          estado: 'ok',
          valor: centavos,
          texto: formatarCurto(item.total),
        });
      }
    }

    return { itensBarra, emDia, comQueda, semVinculo };
  }, [visao]);

  const decisoesItens = useMemo<ItemDecisao[]>(() => {
    if (!visao) return [];
    return visao.alertas.map((alerta) => {
      const chave = alerta.corretor_id ?? alerta.chave_origem;
      const nomeBradesco =
        ('nome_bradesco' in alerta && typeof alerta.nome_bradesco === 'string'
          ? alerta.nome_bradesco
          : null) ??
        nomeBradescoPorChave.get(chave) ??
        null;
      const temNoRanking = rankingPorChave.has(chave);

      return {
        id: `${alerta.chave_origem}-${alerta.tipo}`,
        titulo: `${alerta.nome}: ${
          alerta.tipo === 'producao_negativa' ? 'produção negativa' : 'queda no prêmio aceito'
        } (${formatarMoeda(alerta.valor)})`,
        texto: `${alerta.detalhe}${nomeBradesco ? ` · No Bradesco: ${nomeBradesco}` : ''}`,
        acoes: (
          <>
            {alerta.corretor_id ? (
              <button
                type="button"
                className="vg-btn vg-btn-principal"
                onClick={() => openFicha(alerta.corretor_id)}
              >
                Abrir ficha <span className="sr-only">de {alerta.nome}</span>
              </button>
            ) : null}
            {temNoRanking ? (
              <button
                type="button"
                className="vg-btn"
                onClick={() => selecionarCorretora(chave)}
              >
                Ver detalhe <span className="sr-only">de {alerta.nome}</span>
              </button>
            ) : null}
          </>
        ),
      };
    });
  }, [visao, nomeBradescoPorChave, rankingPorChave, openFicha, selecionarCorretora]);

  const rankingRecorte = useMemo(() => {
    if (!visao || !visao.tem_pel) return [];
    return visao.ranking.slice(0, rankTop).reverse();
  }, [visao, rankTop]);

  const palette = useMemo(() => {
    void theme;
    return getChartPalette();
  }, [theme]);

  const rankingOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const prods = produto ? PRODUTOS_LISTA.filter((p) => p.codigo === produto) : PRODUTOS_LISTA;
    const colorMap: Record<ProdutoProducao, string> = {
      auto: palette.auto,
      residencial: palette.residencial,
      demais_re: palette.demaisRe,
    };

    return {
      animationDuration: 220,
      grid: {
        left: 6,
        right: telaEstreita ? 58 : 78,
        top: 8,
        bottom: 8,
        containLabel: true,
      },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'value',
        splitNumber: telaEstreita ? 3 : 5,
        ...axis,
        axisLabel: {
          ...axis.axisLabel,
          hideOverlap: true,
          formatter: (v: number) => formatarEixoCurto(v),
        },
      },
      yAxis: {
        type: 'category',
        data: rankingRecorte.map((item) => formatarNomeCorretora(item.nome, item.nome_bradesco)),
        ...axis,
        axisLabel: {
          ...axis.axisLabel,
          width: telaEstreita ? 128 : 200,
          overflow: 'truncate',
        },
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
  }, [palette, produto, rankingRecorte, telaEstreita]);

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
            opacity: !competenciaPa || pt.competencia === competenciaPa ? 1 : 0.45,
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
            opacity: !competenciaPa || pt.competencia === competenciaPa ? 1 : 0.45,
            borderColor: palette.surface,
            borderWidth: 1,
            borderRadius: [4, 4, 0, 0],
          },
        })),
        label: {
          show: true,
          position: 'top',
          color: palette.fg3,
          fontSize: telaEstreita ? 10 : 11,
          formatter: (q: { dataIndex: number }) => {
            const pt = evolucaoSerie[q.dataIndex];
            if (!pt) return '';
            const soma = (showAuto ? pt.auto : 0) + pt.re;
            return telaEstreita ? formatarEixoCurto(soma) : formatarCurto(soma);
          },
        },
      });
    }

    return {
      animationDuration: 220,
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
  }, [palette, evolucaoSerie, produto, competenciaPa, telaEstreita]);

  const paretoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const pontos = visao?.pareto.pontos ?? [];
    return {
      animationDuration: 220,
      grid: { left: 8, right: 32, top: 18, bottom: 24, containLabel: true },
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
      animationDuration: 220,
      grid: { left: 6, right: 10, top: 8, bottom: 48, containLabel: true },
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
        axisLabel: {
          ...axis.axisLabel,
          width: telaEstreita ? 110 : 180,
          overflow: 'truncate',
        },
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
  }, [palette, heatmapLinhas, telaEstreita]);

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
      animationDuration: 220,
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
        const item = rankingRecorte[idx];
        if (item) {
          selecionarCorretora(item.corretor_id ?? item.chave_origem);
        }
      }
    },
    [rankingRecorte, selecionarCorretora],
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
        const row = heatmapLinhas[val[1]];
        if (row) {
          if (row.corretor_id) openFicha(row.corretor_id);
        }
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

  const sanfonaItens = useMemo<ItemSanfona[]>(() => {
    if (!visao) return [];
    const paretoSub =
      visao.tem_pel && visao.pareto.total_positivas > 0
        ? `Concentração · ${visao.pareto.n80} de ${visao.pareto.total_positivas} corretoras fazem 80%`
        : 'Concentração da produção (Pareto)';

    return [
      {
        id: 'pareto',
        estado: visao.tem_pel && visao.pareto.pontos.length > 0 ? 'ok' : 'fora',
        titulo: paretoSub,
        conteudo:
          sanfonaAberta === 'pareto' ? (
            visao.tem_pel && visao.pareto.pontos.length > 0 ? (
              <EChart
                option={paretoOption}
                ariaLabel="Gráfico de Pareto da concentração da produção"
                className="chart-box-short"
                height={240}
              />
            ) : (
              <p className="vg-card-sub">
                {visao.tem_pel
                  ? 'Sem corretoras com produção positiva para calcular a concentração.'
                  : 'Mapa/BI sem leitura para esta data.'}
              </p>
            )
          ) : null,
      },
      {
        id: 'heatmap',
        estado: visao.tem_pel && heatmapLinhas.length > 0 ? 'ok' : 'fora',
        titulo: 'Mapa de calor · Top 20 por produto',
        conteudo:
          sanfonaAberta === 'heatmap' ? (
            visao.tem_pel && heatmapLinhas.length > 0 ? (
              <>
                <EChart
                  option={heatmapOption}
                  ariaLabel="Mapa de calor de corretoras por produto"
                  className="chart-box-tall"
                  height={360}
                  onPointClick={handleHeatmapClick}
                />
                <p className="vg-card-sub">Clique em uma célula vinculada para abrir a ficha.</p>
              </>
            ) : (
              <p className="vg-card-sub">
                {visao.tem_pel
                  ? 'Sem dados suficientes para o mapa de calor.'
                  : 'Mapa/BI sem leitura para esta data.'}
              </p>
            )
          ) : null,
      },
      {
        id: 'treemap',
        estado:
          visao.tem_pel && visao.treemap.some((g) => g.itens.length > 0) ? 'ok' : 'fora',
        titulo: 'Composição por produto e corretora',
        conteudo:
          sanfonaAberta === 'treemap' ? (
            visao.tem_pel && visao.treemap.some((g) => g.itens.length > 0) ? (
              <>
                <EChart
                  option={treemapOption}
                  ariaLabel="Treemap de composição por produto e corretora"
                  className="chart-box-tall"
                  height={360}
                  onPointClick={handleTreemapClick}
                />
                <p className="vg-card-sub">Área proporcional à produção. Clique para abrir a ficha.</p>
              </>
            ) : (
              <p className="vg-card-sub">
                {visao.tem_pel
                  ? 'Sem valores positivos para a composição.'
                  : 'Mapa/BI sem leitura para esta data.'}
              </p>
            )
          ) : null,
      },
    ];
  }, [
    visao,
    sanfonaAberta,
    paretoOption,
    heatmapLinhas,
    heatmapOption,
    treemapOption,
    handleHeatmapClick,
    handleTreemapClick,
  ]);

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

  const subtituloPeriodo = useMemo(() => {
    if (!visao) return '';
    const escopoTexto = isCarteira ? 'Sua carteira' : 'Assessoria completa';
    if (!visao.tem_pel || !visao.atualizado_ate) {
      return `${escopoTexto} · Mapa/BI sem leitura nesta referência`;
    }
    const dataFmt = formatarData(visao.atualizado_ate);
    if (periodo === 'mes') {
      return mesIncompleto(visao.atualizado_ate)
        ? `${escopoTexto} · Mês em andamento, dados até ${dataFmt}`
        : `${escopoTexto} · Mês fechado em ${dataFmt}`;
    }
    return `${escopoTexto} · Acumulado no ano até ${dataFmt}`;
  }, [visao, isCarteira, periodo]);

  const prodColorMap: Record<ProdutoProducao, string> = {
    auto: 'var(--s-auto)',
    residencial: 'var(--s-res)',
    demais_re: 'var(--s-dre)',
  };

  const detalheConteudo = corretoraDetalhe ? (
    <VisaoGeralDetalhe
      corretora={corretoraDetalhe}
      periodo={periodo}
      onAbrirFicha={(id) => openFicha(id)}
      onFechar={telaLarga ? undefined : () => setCorretoraSelecionadaChave(null)}
    />
  ) : null;

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={refsLoaded ? atualizadoAte : undefined} />

      <MotionConfig reducedMotion="user">
        <div className="vg">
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
              <header className="vg-topo">
                <div className="vg-titulo-wrap">
                  <h1 className="vg-titulo">Visão geral da produção</h1>
                  <p className="vg-subtitulo">{subtituloPeriodo}</p>
                </div>

                <div className="vg-controles-topo">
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

                  <button
                    type="button"
                    className="vg-filtros-toggle"
                    aria-expanded={filtrosMovelAbertos}
                    onClick={() => setFiltrosMovelAbertos((v) => !v)}
                  >
                    <span>Filtros{qtdFiltrosAtivos > 0 ? ` (${qtdFiltrosAtivos})` : ''}</span>
                  </button>
                </div>
              </header>

              <div
                className="vg-filtros"
                role="region"
                aria-label="Filtros da produção"
                data-movel-aberto={filtrosMovelAbertos || hasActiveFilters ? 'true' : 'false'}
              >
                <div className="vg-filtros-linha">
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
                      className="select vg-select"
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
                    className="input vg-busca"
                    placeholder="Nome, fantasia ou nome no Bradesco"
                    aria-label="Buscar corretora"
                    value={buscaInput}
                    onChange={(e) => setBuscaInput(e.target.value)}
                  />
                </div>

                {hasActiveFilters ? (
                  <div className="vg-chips" aria-label="Filtros ativos">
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
                <div className="alert alert-warn" role="status">
                  {IconWarning}
                  <span>
                    Produção (Mapa/BI) sem leitura para esta data. Ela fica fora da conta da
                    produção líquida; evolução e prêmio aceito seguem disponíveis.
                  </span>
                </div>
              ) : null}

              <section className="vg-placar-card" aria-label="Resultado principal da produção">
                <div className="vg-placar-esq">
                  <div className="vg-placar-rotulo-linha">
                    <span>
                      Produção líquida {perTexto}
                      {produto ? ` · ${PRODUTO_LABEL[produto]}` : ''}
                    </span>
                    {visao.kpis.realizado?.fonte === 'bi_xlsx' ? (
                      <span className="bi-tag" title="Valor complementado pela planilha BI">
                        BI
                      </span>
                    ) : null}
                  </div>

                  <div className="vg-placar-numero-wrap">
                    {visao.tem_pel && visao.kpis.realizado ? (
                      <Numero texto={formatarCurto(visao.kpis.realizado.valor)} />
                    ) : (
                      <span className="vg-placar-sem-leitura">Fora da conta</span>
                    )}
                  </div>

                  <p className="vg-placar-exato">
                    {visao.tem_pel && visao.kpis.realizado
                      ? `Valor exato: ${formatarMoeda2(visao.kpis.realizado.valor)}${
                          visao.atualizado_ate
                            ? ` · dados até ${formatarData(visao.atualizado_ate)}`
                            : ''
                        }`
                      : 'Mapa/BI sem leitura nesta referência.'}
                  </p>

                  <div className="vg-placar-meta">
                    {visao.tem_pel && visao.kpis.pct_real_obj && visao.kpis.objetivo ? (
                      <>
                        <strong>
                          {formatarPctPontos(visao.kpis.pct_real_obj.valor)} do objetivo (
                          {formatarCurto(visao.kpis.objetivo.valor)})
                        </strong>
                        {periodo === 'mes' && visao.ritmo_meta ? (
                          (() => {
                            const totalRitmo = visao.ritmo_meta.linhas.find(
                              (l) => l.produto === 'total',
                            );
                            if (!totalRitmo) return null;
                            const falta = Math.max(totalRitmo.objetivo - totalRitmo.realizado, 0);
                            return (
                              <span>
                                {falta > 0
                                  ? `Faltam ${formatarMoeda2(falta)} para fechar o mês${
                                      totalRitmo.falta_por_dia !== null
                                        ? ` (${formatarMoeda2(totalRitmo.falta_por_dia)} por dia útil)`
                                        : ''
                                    }`
                                  : 'Meta do mês atingida.'}
                              </span>
                            );
                          })()
                        ) : (
                          <span>Percentual publicado pela fonte oficial, sem recálculo.</span>
                        )}
                      </>
                    ) : (
                      <span>
                        {visao.tem_pel
                          ? 'Objetivo oficial indisponível para este recorte.'
                          : 'Objetivo e percentual indisponíveis sem leitura do Mapa/BI.'}
                      </span>
                    )}
                  </div>
                </div>

                <div className="vg-placar-dir">
                  <div className="vg-placar-dir-head">
                    <h2>Situação do valor positivo por corretora</h2>
                  </div>

                  <BarraValor
                    itens={situacaoBarra.itensBarra}
                    estados={ESTADOS_SITUACAO}
                    titulo="Situação da produção positiva por corretora"
                    coluna="Corretora"
                  />

                  <ul className="vg-situacoes-lista">
                    <li className="vg-situacao-item">
                      <span className="vg-situacao-nome">
                        <span className="vg-ponto" data-estado="ok" aria-hidden="true" />
                        <span>
                          Em dia e vinculadas
                          <small>
                            {visao.tem_pel
                              ? `${situacaoBarra.emDia.qtd} ${
                                  situacaoBarra.emDia.qtd === 1 ? 'corretora' : 'corretoras'
                                }`
                              : 'Sem leitura'}
                          </small>
                        </span>
                      </span>
                      <span className="vg-situacao-valor">
                        {visao.tem_pel ? formatarCurto(situacaoBarra.emDia.soma) : '—'}
                      </span>
                    </li>

                    {situacaoBarra.comQueda.qtd > 0 ? (
                      <li className="vg-situacao-item">
                        <span className="vg-situacao-nome">
                          <span className="vg-ponto" data-estado="ruim" aria-hidden="true" />
                          <span>
                            Com queda no prêmio aceito
                            <small>{situacaoBarra.comQueda.qtd} em alerta</small>
                          </span>
                        </span>
                        <span className="vg-situacao-valor">
                          {formatarCurto(situacaoBarra.comQueda.soma)}
                        </span>
                      </li>
                    ) : null}

                    {situacaoBarra.semVinculo.qtd > 0 ? (
                      <li className="vg-situacao-item">
                        <span className="vg-situacao-nome">
                          <span className="vg-ponto" data-estado="espera" aria-hidden="true" />
                          <span>
                            Sem vínculo no CRM
                            <small>{situacaoBarra.semVinculo.qtd} pendentes</small>
                          </span>
                        </span>
                        <span className="vg-situacao-valor">
                          {formatarCurto(situacaoBarra.semVinculo.soma)}
                        </span>
                      </li>
                    ) : null}
                  </ul>

                  {visao.tem_pel && visao.kpis.corretoras_negativas > 0 ? (
                    <p className="vg-card-sub val-down">
                      {visao.kpis.corretoras_negativas}{' '}
                      {visao.kpis.corretoras_negativas === 1
                        ? 'corretora com valor negativo fica fora desta barra e aparece nos avisos abaixo.'
                        : 'corretoras com valor negativo ficam fora desta barra e aparecem nos avisos abaixo.'}
                    </p>
                  ) : null}
                </div>
              </section>

              <section className="vg-metricas" aria-label="Indicadores principais">
                <article className="vg-metrica">
                  <div className="vg-metrica-topo">
                    <span>{isCarteira ? 'Objetivo (carteira)' : 'Objetivo do grupo'}</span>
                    {visao.kpis.pct_real_obj?.fonte === 'bi_xlsx' ? (
                      <span className="bi-tag" title="Valor complementado pela planilha BI">
                        BI
                      </span>
                    ) : null}
                  </div>
                  <div className="vg-metrica-valor">
                    {visao.tem_pel && visao.kpis.pct_real_obj
                      ? formatarPctPontos(visao.kpis.pct_real_obj.valor)
                      : '—'}
                  </div>
                  <div className="vg-metrica-sub">
                    {visao.tem_pel && visao.kpis.objetivo
                      ? `Meta: ${formatarCurto(visao.kpis.objetivo.valor)}`
                      : 'Fora da conta'}
                  </div>
                </article>

                <article className="vg-metrica">
                  <div className="vg-metrica-topo">
                    <span>Itens {perTexto}</span>
                    {visao.kpis.itens?.fonte === 'bi_xlsx' ? (
                      <span className="bi-tag" title="Valor complementado pela planilha BI">
                        BI
                      </span>
                    ) : null}
                  </div>
                  <div className="vg-metrica-valor">
                    {visao.tem_pel && visao.kpis.itens
                      ? formatarInteiro(visao.kpis.itens.valor)
                      : '—'}
                  </div>
                  <div className="vg-metrica-sub">
                    {visao.tem_pel && visao.kpis.ticket_medio !== null
                      ? `Ticket médio ${formatarCurto(visao.kpis.ticket_medio)}`
                      : 'Sem leitura'}
                  </div>
                </article>

                <article className="vg-metrica">
                  <div className="vg-metrica-topo">
                    <span>Corretoras produzindo</span>
                  </div>
                  <div className="vg-metrica-valor">
                    {visao.tem_pel
                      ? `${formatarInteiro(visao.kpis.corretoras_ativas)} / ${formatarInteiro(
                          visao.kpis.corretoras_total,
                        )}`
                      : '—'}
                  </div>
                  <div className="vg-metrica-sub">
                    {visao.tem_pel ? (
                      visao.kpis.corretoras_negativas > 0 ? (
                        <span className="val-down">
                          {visao.kpis.corretoras_negativas} com produção negativa
                        </span>
                      ) : (
                        'Nenhuma com saldo negativo'
                      )
                    ) : (
                      'Sem leitura'
                    )}
                  </div>
                </article>

                <article className="vg-metrica">
                  <div className="vg-metrica-topo">
                    <span>
                      Prêmio aceito ·{' '}
                      {visao.competencia_pa ? formatarCompetencia(visao.competencia_pa) : '—'}
                    </span>
                  </div>
                  <div className="vg-metrica-valor">
                    {visao.tem_pa && visao.kpis.premio_aceito !== null
                      ? formatarCurto(visao.kpis.premio_aceito)
                      : 'Sem leitura'}
                  </div>
                  <div className="vg-metrica-sub">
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
                      `${formatarInteiro(visao.kpis.total_parcelas_pa)} parcelas em ${formatarInteiro(
                        visao.kpis.total_competencias_pa,
                      )} meses`
                    ) : (
                      'Fora da conta'
                    )}
                  </div>
                </article>
              </section>

              <div className="vg-grade">
                <div className="vg-col-principal">
                  <Decisoes
                    rotulo="Corretoras que pedem atenção"
                    titulo={
                      decisoesItens.length > 0
                        ? `${decisoesItens.length} ${
                            decisoesItens.length === 1
                              ? 'corretora pede atenção'
                              : 'corretoras pedem atenção'
                          }`
                        : 'Nada pedindo atenção'
                    }
                    vazio="Nenhuma corretora com produção negativa ou queda relevante no prêmio aceito para os filtros selecionados."
                    itens={decisoesItens}
                  />

                  <VisaoGeralRitmo ritmo={visao.ritmo_meta} isCarteira={isCarteira} />

                  <section className="vg-card" aria-labelledby="vg-ranking-titulo">
                    <div className="vg-card-head">
                      <div>
                        <h2 id="vg-ranking-titulo" className="vg-card-titulo">
                          Ranking de corretoras
                        </h2>
                        <p className="vg-card-sub">
                          Produção líquida {periodo === 'mes' ? 'do mês' : 'acumulada no ano'}
                          {produto ? ` · ${PRODUTO_LABEL[produto]}` : ' por produto'}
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
                          height={Math.max(280, rankingRecorte.length * 28 + 44)}
                          onPointClick={handleRankingClick}
                        />
                        <p className="vg-card-sub">
                          Clique em uma barra para ver o detalhamento ou abrir a ficha.
                        </p>
                      </>
                    ) : (
                      <p className="vg-card-sub">
                        {visao.tem_pel
                          ? 'Nenhuma corretora encontrada para os filtros aplicados.'
                          : 'Mapa/BI sem leitura para esta data.'}
                      </p>
                    )}
                  </section>

                  <section className="vg-card" aria-labelledby="vg-evolucao-titulo">
                    <div className="vg-card-head">
                      <div>
                        <h2 id="vg-evolucao-titulo" className="vg-card-titulo">
                          Evolução mensal · prêmio aceito
                        </h2>
                        <p className="vg-card-sub">
                          Auto e RE por competência. Clique em um mês para selecionar.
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
                      <p className="vg-card-sub">
                        Sem relatórios de prêmio aceito importados para exibir a evolução mensal.
                      </p>
                    )}
                  </section>

                  <div className="vg-sanfona-wrap">
                    <p className="vg-sanfona-titulo-sec">Análises detalhadas</p>
                    <Sanfona
                      itens={sanfonaItens}
                      aberto={sanfonaAberta}
                      onAbrir={setSanfonaAberta}
                    />
                  </div>
                </div>

                <aside className="vg-col-apoio" aria-label="Mix, destaques e detalhe">
                  {telaLarga && detalheConteudo ? (
                    <section
                      ref={detalheRef}
                      tabIndex={-1}
                      className="vg-card"
                      aria-label="Detalhe da corretora selecionada"
                    >
                      {detalheConteudo}
                    </section>
                  ) : null}

                  <section className="vg-card" aria-labelledby="vg-mix-titulo">
                    <div>
                      <h2 id="vg-mix-titulo" className="vg-card-titulo">
                        Mix por produto
                      </h2>
                      <p className="vg-card-sub">Clique em um ramo para filtrar o painel</p>
                    </div>

                    {visao.tem_pel && visao.mix.length > 0 ? (
                      <div
                        className="vg-mix-lista"
                        role="group"
                        aria-label="Atalho de filtro por produto"
                      >
                        {visao.mix.map((item) => {
                          const selecionado = produto === item.produto;
                          const apagado = Boolean(produto && !selecionado);
                          return (
                            <button
                              key={item.produto}
                              type="button"
                              className="vg-mix-item"
                              aria-pressed={selecionado}
                              data-apagado={apagado || undefined}
                              onClick={() => toggleProdutoCrossFilter(item.produto)}
                            >
                              <div className="vg-mix-linha">
                                <span className="vg-mix-nome">
                                  <span
                                    className="vg-mix-swatch"
                                    style={{ background: prodColorMap[item.produto] }}
                                    aria-hidden="true"
                                  />
                                  <span>{PRODUTO_LABEL[item.produto]}</span>
                                </span>
                                <span className="vg-mix-valores">
                                  {formatarPctPontos(item.pct)} · {formatarCurto(item.valor)}
                                </span>
                              </div>
                              <div className="vg-mix-barra-fundo" aria-hidden="true">
                                <div
                                  className="vg-mix-barra-valor"
                                  style={{
                                    width: `${Math.max(0, Math.min(100, item.pct))}%`,
                                    background: prodColorMap[item.produto],
                                  }}
                                />
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="vg-card-sub">Mapa/BI sem leitura para o mix.</p>
                    )}
                  </section>

                  <section className="vg-card" aria-labelledby="vg-insights-titulo">
                    <div>
                      <h2 id="vg-insights-titulo" className="vg-card-titulo">
                        Destaques
                      </h2>
                      <p className="vg-card-sub">Calculados sobre as corretoras visíveis</p>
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
                      <p className="vg-card-sub">Sem destaques para os filtros atuais.</p>
                    )}
                  </section>
                </aside>
              </div>
            </>
          ) : null}
        </div>

        {!telaLarga ? (
          <Folha
            aberta={Boolean(corretoraSelecionadaChave && detalheConteudo)}
            rotulo="Detalhe da corretora"
            onFechar={() => setCorretoraSelecionadaChave(null)}
          >
            {detalheConteudo}
          </Folha>
        ) : null}
      </MotionConfig>
    </AppShell>
  );
}
