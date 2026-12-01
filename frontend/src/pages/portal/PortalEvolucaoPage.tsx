import { useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import {
  formatarSeguradora,
  getPortalEvolucao,
  type PortalEvolucao,
  type PortalEvolucaoPonto,
  type PortalProduto,
} from '../../api/portal';
import { EChart } from '../../components/producao/EChart';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import {
  buildAxisStyle,
  buildTooltipStyle,
  getChartPalette,
} from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import {
  formatarCompetencia,
  formatarCurto,
  formatarEixoCurto,
  formatarMoeda,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';
import { usePortal } from './PortalContext';

function totalPonto(pt: PortalEvolucaoPonto): number {
  if (pt.valor !== null && pt.valor !== undefined) {
    return pt.valor;
  }
  const auto = pt.auto ?? 0;
  const re = pt.re ?? (pt.residencial ?? 0) + (pt.demais_re ?? 0);
  return auto + re;
}

export function PortalEvolucaoPage() {
  useDocumentTitle('Evolução · Portal do corretor');

  const {
    referenciasLoading,
    referenciasError,
    seguradora,
    seguradoraAtual,
    reloadReferencias,
    handlePortalError,
  } = usePortal();

  const [produto, setProduto] = useState<PortalProduto | ''>('');
  const [dados, setDados] = useState<PortalEvolucao | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [reloadState, setReloadState] = useState({ count: 0, bypass: false });

  const temSeguradora = Boolean(seguradoraAtual && seguradora);
  const requestKey = temSeguradora ? `${seguradora}:${produto}:${reloadState.count}` : null;
  const loading = referenciasLoading || (requestKey !== null && settledKey !== requestKey);

  useEffect(() => {
    if (referenciasLoading || !temSeguradora || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getPortalEvolucao(
      {
        seguradora,
        produto: produto || undefined,
      },
      {
        signal: controller.signal,
        bypassCache: reloadState.bypass,
      },
    )
      .then((res) => {
        if (!active) return;
        setDados(res);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (handlePortalError(error) === 'handled') return;
        setPageError('Não foi possível carregar sua evolução agora.');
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
    referenciasLoading,
    temSeguradora,
    requestKey,
    seguradora,
    produto,
    reloadState.bypass,
    handlePortalError,
  ]);

  const palette = getChartPalette();
  const serie = useMemo(() => dados?.serie ?? [], [dados]);
  const temQuebraAutoRe = useMemo(
    () => !produto && serie.some((pt) => pt.auto !== undefined || pt.re !== undefined),
    [produto, serie],
  );

  const chartOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const categories = serie.map((pt) => formatarCompetencia(pt.competencia));

    if (temQuebraAutoRe) {
      return {
        animationDuration: 300,
        grid: { left: 8, right: 8, top: 24, bottom: 8, containLabel: true },
        tooltip: {
          ...buildTooltipStyle(palette, 'axis'),
          valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
        },
        xAxis: { type: 'category', data: categories, ...axis },
        yAxis: {
          type: 'value',
          ...axis,
          axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
        },
        series: [
          {
            name: 'Auto',
            type: 'bar',
            stack: 'portal-evo',
            barMaxWidth: 32,
            data: serie.map((pt) => pt.auto ?? 0),
            itemStyle: { color: palette.auto, borderColor: palette.surface, borderWidth: 1 },
          },
          {
            name: 'RE',
            type: 'bar',
            stack: 'portal-evo',
            barMaxWidth: 32,
            data: serie.map((pt) => pt.re ?? (pt.residencial ?? 0) + (pt.demais_re ?? 0)),
            itemStyle: {
              color: palette.demaisRe,
              borderColor: palette.surface,
              borderWidth: 1,
              borderRadius: [4, 4, 0, 0],
            },
          },
        ],
      };
    }

    const corSerie =
      produto === 'auto'
        ? palette.auto
        : produto === 'residencial'
          ? palette.residencial
          : produto === 'demais_re'
            ? palette.demaisRe
            : palette.gold;

    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 24, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: { type: 'category', data: categories, ...axis },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: produto ? PRODUTO_LABEL[produto] : 'Produção',
          type: 'bar',
          barMaxWidth: 32,
          data: serie.map((pt) => totalPonto(pt)),
          itemStyle: { color: corSerie, borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  }, [palette, serie, temQuebraAutoRe, produto]);

  return (
    <div className="portal-section">
      <div className="portal-page-head">
        <div>
          <h1 className="page-title">Evolução</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `Histórico mensal · ${formatarSeguradora(seguradoraAtual.codigo, seguradoraAtual.nome)}`
              : 'Acompanhe sua evolução mês a mês.'}
          </p>
        </div>
      </div>

      {temSeguradora ? (
        <div className="portal-filters" role="region" aria-label="Filtro de produto da evolução">
          <div className="seg-control portal-seg-scroll" role="group" aria-label="Produto">
            <button
              type="button"
              className="seg-btn"
              aria-pressed={produto === ''}
              onClick={() => setProduto('')}
            >
              Todos
            </button>
            {PRODUTOS_LISTA.map((item) => (
              <button
                key={item.codigo}
                type="button"
                className="seg-btn"
                aria-pressed={produto === item.codigo}
                onClick={() => setProduto(item.codigo)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {referenciasError ? (
        <ProducaoErro mensagem={referenciasError} onRetry={() => reloadReferencias(true)} />
      ) : pageError ? (
        <ProducaoErro
          mensagem={pageError}
          onRetry={() => setReloadState((prev) => ({ count: prev.count + 1, bypass: true }))}
        />
      ) : loading ? (
        <ProducaoSkeleton label="Carregando evolução…" />
      ) : !temSeguradora || serie.length === 0 ? (
        <ProducaoVazio
          titulo="Sua produção ainda não foi carregada"
          descricao="Não há competências publicadas para montar a evolução no período selecionado."
        />
      ) : (
        <>
          <section className="chart-card">
            <div className="chart-card-head">
              <div>
                <h2 className="chart-card-title">Produção por competência</h2>
                <p className="chart-card-sub">
                  {produto ? PRODUTO_LABEL[produto] : 'Todos os produtos'}
                </p>
              </div>
              {temQuebraAutoRe ? (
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
              ) : null}
            </div>
            <EChart
              option={chartOption}
              ariaLabel="Gráfico de evolução mensal da sua produção"
              className="chart-box-short"
              height={240}
            />
          </section>

          <section className="chart-card" aria-label="Detalhamento mensal">
            <h2 className="chart-card-title">Resumo por mês</h2>
            <ul className="portal-evolucao-list">
              {[...serie].reverse().map((pt) => (
                <li key={pt.competencia} className="portal-evolucao-item">
                  <span className="portal-evolucao-mes">{formatarCompetencia(pt.competencia)}</span>
                  <span className="portal-evolucao-val tabular">
                    {formatarCurto(totalPonto(pt))}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
