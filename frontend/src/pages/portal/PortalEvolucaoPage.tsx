import { useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  formatarSeguradora,
  formatPortalRateLimitError,
  getPortalEvolucao,
  parsePortalDecimal,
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

function valorAuto(pt: PortalEvolucaoPonto): number {
  return parsePortalDecimal(pt.auto) ?? 0;
}

function valorRe(pt: PortalEvolucaoPonto): number {
  return parsePortalDecimal(pt.re) ?? 0;
}

function totalPonto(pt: PortalEvolucaoPonto): number {
  return valorAuto(pt) + valorRe(pt);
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
        if (error instanceof ApiError && error.status === 429) {
          setPageError(formatPortalRateLimitError(error));
          return;
        }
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
  const temQuebraAutoRe = !produto && serie.length > 0;

  const chartOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const categories = serie.map((pt) => formatarCompetencia(pt.competencia));

    if (temQuebraAutoRe) {
      return {
        animation: false,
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
            data: serie.map((pt) => valorAuto(pt)),
            itemStyle: { color: palette.auto, borderColor: palette.surface, borderWidth: 1 },
          },
          {
            name: 'RE',
            type: 'bar',
            stack: 'portal-evo',
            barMaxWidth: 32,
            data: serie.map((pt) => valorRe(pt)),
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
      animation: false,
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
      <header className="portal-page-head">
        <div>
          <h1 className="page-title">Evolução</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `Histórico mensal · ${formatarSeguradora(seguradoraAtual.codigo)}`
              : 'Acompanhe sua evolução mês a mês.'}
          </p>
        </div>
      </header>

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
        <div className="portal-evolucao-layout">
          <section className="chart-card" aria-describedby="portal-evolucao-resumo">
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

          <section className="chart-card portal-evolucao-resumo" aria-labelledby="portal-evolucao-resumo">
            <h2 id="portal-evolucao-resumo" className="chart-card-title">Resumo por mês</h2>
            <table className="portal-evolucao-table" aria-labelledby="portal-evolucao-resumo">
              <thead>
                <tr>
                  <th scope="col">Mês</th>
                  {temQuebraAutoRe ? (
                    <>
                      <th scope="col">Auto</th>
                      <th scope="col">RE</th>
                    </>
                  ) : null}
                  <th scope="col">Total</th>
                </tr>
              </thead>
              <tbody>
                {[...serie].reverse().map((pt) => (
                  <tr key={pt.competencia}>
                    <th scope="row">{formatarCompetencia(pt.competencia)}</th>
                    {temQuebraAutoRe ? (
                      <>
                        <td>{formatarMoeda(valorAuto(pt))}</td>
                        <td>{formatarMoeda(valorRe(pt))}</td>
                      </>
                    ) : null}
                    <td className="portal-evolucao-val">{formatarCurto(totalPonto(pt))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </div>
  );
}
