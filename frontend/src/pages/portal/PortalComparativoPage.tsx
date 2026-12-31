import { useEffect, useId, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  formatarSeguradora,
  formatPortalRateLimitError,
  getPortalComparativo,
  type PortalComparativo,
  type PortalModoComparativo,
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
import { formatarData } from '../../utils/documentos';
import {
  formatarCurto,
  formatarEixoCurto,
  formatarMoeda,
  formatarPctPontos,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';
import { usePortal } from './PortalContext';

function formatarProdutoComparativo(produto: string): string {
  if (produto in PRODUTO_LABEL) {
    return PRODUTO_LABEL[produto as keyof typeof PRODUTO_LABEL];
  }
  return 'Total';
}

export function PortalComparativoPage() {
  useDocumentTitle('Comparativo · Portal do corretor');

  const {
    referenciasLoading,
    referenciasError,
    seguradora,
    seguradoraAtual,
    reloadReferencias,
    handlePortalError,
  } = usePortal();

  const [modo, setModo] = useState<PortalModoComparativo>('proporcional');
  const [produto, setProduto] = useState<PortalProduto | ''>('');
  const [referenciaSelecionada, setReferenciaSelecionada] = useState('');
  const [dados, setDados] = useState<PortalComparativo | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [reloadState, setReloadState] = useState({ count: 0, bypass: false });

  const refSelectId = useId();

  const referenciasMapa = useMemo(() => {
    const lista = seguradoraAtual?.mapa ?? [];
    return [...lista].sort((a, b) => b.referencia.localeCompare(a.referencia));
  }, [seguradoraAtual]);

  const referenciaAtiva = useMemo(() => {
    if (
      referenciaSelecionada &&
      referenciasMapa.some((item) => item.referencia === referenciaSelecionada)
    ) {
      return referenciaSelecionada;
    }
    return referenciasMapa[0]?.referencia ?? '';
  }, [referenciaSelecionada, referenciasMapa]);

  const temReferencia = Boolean(seguradoraAtual && seguradora && referenciaAtiva);
  const requestKey = temReferencia
    ? `${seguradora}:${referenciaAtiva}:${modo}:${produto}:${reloadState.count}`
    : null;
  const loading = referenciasLoading || (requestKey !== null && settledKey !== requestKey);

  useEffect(() => {
    if (referenciasLoading || !temReferencia || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getPortalComparativo(
      {
        seguradora,
        referencia: referenciaAtiva,
        modo,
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
        setPageError('Não foi possível carregar o comparativo anual agora.');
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
    temReferencia,
    requestKey,
    seguradora,
    referenciaAtiva,
    modo,
    produto,
    reloadState.bypass,
    handlePortalError,
  ]);

  const palette = getChartPalette();
  const rotuloBase = dados?.rotulo_base ?? (dados?.base_estimada ? 'base estimada' : null);

  const chartOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const anoAnt = String(dados?.ano_anterior ?? 2025);
    const anoAtu = String(dados?.ano_atual ?? 2026);
    const labelCategoria = dados
      ? formatarProdutoComparativo(dados.produto)
      : produto
        ? PRODUTO_LABEL[produto]
        : 'Total';

    return {
      animation: false,
      grid: { left: 8, right: 8, top: 24, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: { type: 'category', data: [labelCategoria], ...axis },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: rotuloBase ? `${anoAnt} (${rotuloBase})` : anoAnt,
          type: 'bar',
          barGap: '14%',
          barMaxWidth: 36,
          data: [dados?.valor_base ?? 0],
          itemStyle: { color: palette.base, borderRadius: [4, 4, 0, 0] },
        },
        {
          name: anoAtu,
          type: 'bar',
          barMaxWidth: 36,
          data: [dados?.valor_atual ?? 0],
          itemStyle: { color: palette.gold, borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  }, [palette, dados, produto, rotuloBase]);

  const anoAnterior =
    dados?.ano_anterior ??
    (referenciaAtiva ? Number.parseInt(referenciaAtiva.slice(0, 4), 10) - 1 : 2025);

  const semProducao =
    dados !== null && dados.valor_atual === null && dados.valor_base === null;
  const baseIndisponivel = dados !== null && dados.valor_base === null;
  const diferenca =
    dados !== null && dados.valor_atual !== null && dados.valor_base !== null
      ? dados.valor_atual - dados.valor_base
      : null;

  return (
    <div className="portal-section">
      <header className="portal-page-head">
        <div>
          <h1 className="page-title">Comparativo anual</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `Sua produção ano contra ano · ${formatarSeguradora(seguradoraAtual.codigo)}`
              : 'Compare sua produção atual com a base do ano anterior.'}
          </p>
        </div>
      </header>

      {temReferencia ? (
        <div className="portal-filters" role="region" aria-label="Filtros do comparativo">
          <div className="seg-control portal-seg-full" role="group" aria-label="Modo de comparação">
            <button
              type="button"
              className="seg-btn"
              aria-pressed={modo === 'proporcional'}
              onClick={() => setModo('proporcional')}
            >
              Mesmo período
            </button>
            <button
              type="button"
              className="seg-btn"
              aria-pressed={modo === 'ano_cheio'}
              onClick={() => setModo('ano_cheio')}
            >
              {anoAnterior} cheio
            </button>
          </div>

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

          {referenciasMapa.length > 1 ? (
            <div className="portal-filter-field">
              <label htmlFor={refSelectId} className="sr-only">
                Referência
              </label>
              <select
                id={refSelectId}
                aria-label="Referência"
                className="select portal-select"
                value={referenciaAtiva}
                onChange={(event) => setReferenciaSelecionada(event.target.value)}
              >
                {referenciasMapa.map((item) => (
                  <option key={item.referencia} value={item.referencia}>
                    Ref. {formatarData(item.referencia)}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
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
        <ProducaoSkeleton label="Carregando comparativo…" />
      ) : !temReferencia || !dados || semProducao ? (
        <ProducaoVazio
          titulo="Sua produção ainda não foi carregada"
          descricao="Assim que houver relatórios publicados, o comparativo anual ficará disponível."
        />
      ) : (
        <>
          <section className="portal-kpi-hero-grid" id="portal-comparativo-resumo" aria-label="Resumo do comparativo">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                <span>
                  {dados.ano_atual} até {formatarData(dados.referencia)}
                </span>
              </div>
              <div className="kpi-value">{formatarMoeda(dados.valor_atual)}</div>
              <div className="kpi-sub">
                {dados.variacao_pct !== null ? (
                  <span className={dados.variacao_pct >= 0 ? 'val-up' : 'val-down'}>
                    {dados.variacao_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(Math.abs(dados.variacao_pct))} contra {dados.ano_anterior}
                  </span>
                ) : (
                  'Sem variação calculada'
                )}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>
                  Base {dados.ano_anterior}{' '}
                  {modo === 'ano_cheio' ? '(ano cheio)' : '(mesmo período)'}
                </span>
                {rotuloBase ? <span className="badge badge-warn">{rotuloBase}</span> : null}
              </div>
              <div className="kpi-value">{formatarMoeda(dados.valor_base)}</div>
              <div className="kpi-sub">
                {diferenca !== null ? (
                  <span className={diferenca >= 0 ? 'val-up' : 'val-down'}>
                    Diferença: {diferenca >= 0 ? '+' : '−'}
                    {formatarCurto(Math.abs(diferenca))}
                  </span>
                ) : (
                  'Base do ano anterior indisponível'
                )}
              </div>
            </article>
          </section>

          {rotuloBase ? (
            <p className="chart-note">
              A comparação utiliza base estimada calculada proporcionalmente a partir da sua própria
              produção.
            </p>
          ) : baseIndisponivel ? (
            <p className="chart-note">
              Ainda não há base de {dados.ano_anterior} para o modo e recorte selecionados.
            </p>
          ) : null}

          {!baseIndisponivel ? (
            <section className="chart-card" aria-describedby="portal-comparativo-resumo">
              <div className="chart-card-head">
                <div>
                  <h2 className="chart-card-title">
                    {dados.ano_anterior} × {dados.ano_atual}
                  </h2>
                  <p className="chart-card-sub">
                    {rotuloBase
                      ? 'Comparativo com base estimada do período anterior'
                      : 'Comparativo com base oficial do período anterior'}
                  </p>
                </div>
                <div className="chart-legend">
                  <span className="chart-legend-item">
                    <span
                      className="chart-legend-swatch"
                      style={{ background: 'var(--s-base)' }}
                      aria-hidden="true"
                    />
                    <span>
                      {dados.ano_anterior}
                      {rotuloBase ? ` (${rotuloBase})` : ''}
                    </span>
                  </span>
                  <span className="chart-legend-item">
                    <span
                      className="chart-legend-swatch"
                      style={{ background: 'var(--schmid-dourado)' }}
                      aria-hidden="true"
                    />
                    <span>{dados.ano_atual}</span>
                  </span>
                </div>
              </div>

              <EChart
                option={chartOption}
                ariaLabel="Comparativo anual da sua produção"
                className="chart-box-short"
                height={240}
              />
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
