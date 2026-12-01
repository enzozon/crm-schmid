import { useEffect, useId, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  formatarSeguradora,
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
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';
import { usePortal } from './PortalContext';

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
  const [baseAusente, setBaseAusente] = useState(false);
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
        setBaseAusente(Boolean(res.base_indisponivel));
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (handlePortalError(error) === 'handled') return;
        if (error instanceof ApiError && error.status === 409) {
          setBaseAusente(true);
          setDados(null);
          setPageError(null);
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

  const chartOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const anoAnt = String(dados?.ano_anterior ?? 2025);
    const anoAtu = String(dados?.ano_atual ?? 2026);
    const porProd = dados?.por_produto ?? [];

    const labels =
      porProd.length > 0
        ? porProd.map((item) => PRODUTO_LABEL[item.produto])
        : [produto ? PRODUTO_LABEL[produto] : 'Total'];
    const serieBase =
      porProd.length > 0
        ? porProd.map((item) => item.valor_base ?? 0)
        : [dados?.valor_base ?? 0];
    const serieAtual =
      porProd.length > 0
        ? porProd.map((item) => item.valor_atual ?? 0)
        : [dados?.valor_atual ?? 0];

    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 24, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: { type: 'category', data: labels, ...axis },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: dados?.base_estimada ? `${anoAnt} (base estimada)` : anoAnt,
          type: 'bar',
          barGap: '14%',
          barMaxWidth: 36,
          data: serieBase,
          itemStyle: { color: palette.base, borderRadius: [4, 4, 0, 0] },
        },
        {
          name: anoAtu,
          type: 'bar',
          barMaxWidth: 36,
          data: serieAtual,
          itemStyle: { color: palette.gold, borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  }, [palette, dados, produto]);

  const anoAnterior =
    dados?.ano_anterior ??
    (referenciaAtiva ? Number.parseInt(referenciaAtiva.slice(0, 4), 10) - 1 : 2025);
  const permiteAnoCheio = dados?.permite_ano_cheio ?? true;

  return (
    <div className="portal-section">
      <div className="portal-page-head">
        <div>
          <h1 className="page-title">Comparativo anual</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `Sua produção ano contra ano · ${formatarSeguradora(seguradoraAtual.codigo, seguradoraAtual.nome)}`
              : 'Compare sua produção atual com a base do ano anterior.'}
          </p>
        </div>
      </div>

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
              disabled={!permiteAnoCheio}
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
      ) : !temReferencia ? (
        <ProducaoVazio
          titulo="Sua produção ainda não foi carregada"
          descricao="Assim que houver relatórios publicados, o comparativo anual ficará disponível."
        />
      ) : baseAusente || !dados ? (
        <ProducaoVazio
          titulo="Base do ano anterior indisponível"
          descricao="Ainda não há base do ano anterior para o recorte selecionado."
        />
      ) : (
        <>
          <section className="portal-kpi-hero-grid" aria-label="Resumo do comparativo">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                <span>
                  {dados.ano_atual}
                  {dados.referencia ? ` até ${formatarData(dados.referencia)}` : ''}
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
                {dados.base_estimada ? (
                  <span className="badge badge-warn">base estimada</span>
                ) : null}
              </div>
              <div className="kpi-value">{formatarMoeda(dados.valor_base)}</div>
              <div className="kpi-sub">
                {dados.diferenca !== null ? (
                  <span className={dados.diferenca >= 0 ? 'val-up' : 'val-down'}>
                    Diferença: {dados.diferenca >= 0 ? '+' : '−'}
                    {formatarCurto(Math.abs(dados.diferenca))}
                  </span>
                ) : (
                  '—'
                )}
                {dados.itens_atual !== null && dados.itens_atual !== undefined
                  ? ` · ${formatarInteiro(dados.itens_atual)} itens`
                  : ''}
              </div>
            </article>
          </section>

          {dados.base_estimada || dados.nota_metodo ? (
            <p className="chart-note">
              {dados.nota_metodo ??
                'A comparação utiliza base estimada calculada proporcionalmente a partir da sua própria produção.'}
            </p>
          ) : null}

          <section className="chart-card">
            <div className="chart-card-head">
              <div>
                <h2 className="chart-card-title">
                  {dados.ano_anterior} × {dados.ano_atual}
                </h2>
                <p className="chart-card-sub">
                  {dados.base_estimada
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
                    {dados.base_estimada ? ' (base estimada)' : ''}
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
        </>
      )}
    </div>
  );
}
