import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  consultarParcelasCorretora,
  getEvolucaoProducao,
  getFichaCorretoraProducao,
  getReferenciasProducao,
  PARCELAS_POR_PAGINA,
  type ConsultaParcelasResponse,
  type EvolucaoProducao,
  type FichaCorretoraProducao,
  type FonteProducao,
  type ReferenciasProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconArrowLeft, IconExternalLink } from '../../components/Icons';
import { EChart } from '../../components/producao/EChart';
import { formatarNomeCorretora, NomeCorretora } from '../../components/producao/NomeCorretora';
import { ProducaoErro, ProducaoSkeleton } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import {
  buildAxisStyle,
  buildTooltipStyle,
  getChartPalette,
} from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  formatarCompetencia,
  formatarCurto,
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarMoeda2,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';

function renderFonteDiscreta(fonte: FonteProducao | null) {
  if (fonte === 'bi_xlsx') {
    return (
      <>
        {' '}
        <span className="bi-tag" title="Valor complementado pelo BI">
          BI
        </span>
      </>
    );
  }
  if (fonte === 'api_bradesco') {
    return (
      <>
        {' '}
        <span className="bi-tag" title="Fonte: API Bradesco">
          API
        </span>
      </>
    );
  }
  return null;
}

interface ProducaoFichaPageProps {
  corretorId: string;
}

export function ProducaoFichaPage({ corretorId }: ProducaoFichaPageProps) {
  const { clearSession } = useAuth();
  const { location, navigate } = useRouter();
  const initialCompetenciaPa = useMemo(
    () => new URLSearchParams(location.search).get('competencia_pa')?.trim() ?? '',
    [location.search],
  );

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [ficha, setFicha] = useState<FichaCorretoraProducao | null>(null);
  const [fichaCompetencia, setFichaCompetencia] = useState(initialCompetenciaPa);
  const [evolucao, setEvolucao] = useState<EvolucaoProducao | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  // Parcelas aceitas (única tela com segurado_nome; busca sempre no corpo do POST)
  const [competenciaPa, setCompetenciaPa] = useState(initialCompetenciaPa);
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [pagina, setPagina] = useState(1);
  const [parcelasReloadKey, setParcelasReloadKey] = useState(0);
  const [parcelas, setParcelas] = useState<ConsultaParcelasResponse | null>(null);
  const [parcelasSettledKey, setParcelasSettledKey] = useState<string | null>(null);
  const [parcelasError, setParcelasError] = useState<string | null>(null);

  const compSelectId = useId();
  const buscaInputId = useId();

  const nomeBradesco =
    ficha && 'nome_bradesco' in ficha && typeof ficha.nome_bradesco === 'string'
      ? ficha.nome_bradesco
      : null;

  useDocumentTitle(
    ficha
      ? `${formatarNomeCorretora(ficha.nome, nomeBradesco)} · Bradesco · Produção`
      : 'Ficha da corretora · Bradesco',
  );

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const requestKey = `${corretorId}:${reloadKey}`;
  const loading = settledKey !== requestKey;

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    Promise.all([
      getReferenciasProducao(controller.signal),
      getFichaCorretoraProducao(
        corretorId,
        { periodo: 'mes', competencia_pa: initialCompetenciaPa || undefined },
        controller.signal,
      ),
      getEvolucaoProducao({ corretor_id: corretorId }, controller.signal),
    ])
      .then(([refsData, fichaData, evoData]) => {
        if (!active) return;
        setReferencias(refsData);
        setFicha(fichaData);
        setEvolucao(evoData);
        setNotFound(false);
        setPageError(null);
        const ultima =
          fichaData.kpis.competencia_pa_atual ??
          refsData.premio[refsData.premio.length - 1]?.competencia ??
          '';
        const compResolvida = initialCompetenciaPa || ultima;
        setCompetenciaPa((prev) => prev || compResolvida);
        setFichaCompetencia(compResolvida);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 404) {
            setNotFound(true);
            setFicha(null);
            setPageError(null);
            return;
          }
        }
        setPageError('Não foi possível carregar a ficha da corretora.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [corretorId, requestKey, initialCompetenciaPa, handleUnauthorized]);

  // Atualiza os KPIs de PA na ficha quando o usuário troca a competência no seletor
  useEffect(() => {
    if (!ficha || !competenciaPa || competenciaPa === fichaCompetencia) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getFichaCorretoraProducao(
      corretorId,
      { periodo: 'mes', competencia_pa: competenciaPa },
      controller.signal,
    )
      .then((fichaData) => {
        if (!active) return;
        setFicha(fichaData);
        setFichaCompetencia(competenciaPa);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [corretorId, ficha, competenciaPa, fichaCompetencia, handleUnauthorized]);

  const parcelasRequestKey =
    ficha && competenciaPa
      ? JSON.stringify({ corretorId, competenciaPa, buscaAplicada, pagina, parcelasReloadKey })
      : null;
  const parcelasLoading =
    parcelasRequestKey !== null && parcelasSettledKey !== parcelasRequestKey;

  // Consulta parcelas via POST (busca no corpo, nunca na URL)
  useEffect(() => {
    if (!ficha || !competenciaPa || !parcelasRequestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    consultarParcelasCorretora(
      corretorId,
      {
        competencia: competenciaPa,
        busca: buscaAplicada || undefined,
        pagina,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return;
        setParcelas(res);
        setParcelasError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setParcelasError('Não foi possível consultar as parcelas aceitas.');
      })
      .finally(() => {
        if (!active) return;
        setParcelasSettledKey(parcelasRequestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [
    corretorId,
    ficha,
    competenciaPa,
    buscaAplicada,
    pagina,
    parcelasRequestKey,
    handleUnauthorized,
  ]);

  const handleBuscaSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBuscaAplicada(buscaInput.trim());
    setPagina(1);
  };

  const palette = getChartPalette();

  const evolucaoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const serie = evolucao?.serie ?? [];
    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 24, bottom: 6, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'category',
        data: serie.map((pt) => formatarCompetencia(pt.competencia)),
        ...axis,
      },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: 'Auto',
          type: 'bar',
          stack: 'pa',
          barWidth: '50%',
          data: serie.map((pt) => pt.auto),
          itemStyle: { color: palette.auto, borderColor: palette.surface, borderWidth: 1 },
        },
        {
          name: 'RE',
          type: 'bar',
          stack: 'pa',
          barWidth: '50%',
          data: serie.map((pt) => pt.re),
          itemStyle: {
            color: palette.demaisRe,
            borderColor: palette.surface,
            borderWidth: 1,
            borderRadius: [4, 4, 0, 0],
          },
          label: {
            show: true,
            position: 'top',
            color: palette.fg3,
            fontSize: 11,
            formatter: (q: { dataIndex: number }) => {
              const pt = serie[q.dataIndex];
              if (!pt) return '';
              const total = pt.auto + pt.re;
              return total > 0 ? formatarCurto(total) : '';
            },
          },
        },
      ],
    };
  }, [palette, evolucao]);

  const produtosOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const colorMap = {
      auto: palette.auto,
      residencial: palette.residencial,
      demais_re: palette.demaisRe,
    };
    const porProd = new Map((ficha?.por_produto ?? []).map((item) => [item.produto, item]));
    const temAlgumAno = (ficha?.por_produto ?? []).some((item) => item.ano !== null);
    const temAlgumMes = (ficha?.por_produto ?? []).some((item) => item.mes !== null);
    const totalAno = temAlgumAno
      ? (ficha?.por_produto ?? []).reduce((acc, item) => acc + (item.ano ?? 0), 0)
      : null;
    const totalMes = temAlgumMes
      ? (ficha?.por_produto ?? []).reduce((acc, item) => acc + (item.mes ?? 0), 0)
      : null;

    return {
      animationDuration: 300,
      grid: { left: 8, right: 82, top: 8, bottom: 8, containLabel: true },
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
        data: ['Acumulado do ano', 'Mês'],
        ...axis,
      },
      series: PRODUTOS_LISTA.map((prod, idx) => {
        const row = porProd.get(prod.codigo);
        return {
          name: prod.label,
          type: 'bar',
          stack: 'pel',
          barWidth: 22,
          data: [row?.ano ?? null, row?.mes ?? null],
          itemStyle: {
            color: colorMap[prod.codigo],
            borderColor: palette.surface,
            borderWidth: 1,
            borderRadius: idx === PRODUTOS_LISTA.length - 1 ? [0, 4, 4, 0] : 0,
          },
          label:
            idx === PRODUTOS_LISTA.length - 1
              ? {
                  show: true,
                  position: 'right',
                  color: palette.fg2,
                  fontSize: 11.5,
                  formatter: (q: { dataIndex: number }) =>
                    formatarCurto(q.dataIndex === 0 ? totalAno : totalMes),
                }
              : undefined,
        };
      }),
    };
  }, [palette, ficha]);

  const totalPaginas = parcelas
    ? Math.max(1, Math.ceil(parcelas.total / Math.max(1, parcelas.por_pagina || PARCELAS_POR_PAGINA)))
    : 1;

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={ficha?.referencia ?? referencias?.atual?.referencia ?? null} />

      <Link to="/producao/bradesco/corretoras" className="back-link">
        {IconArrowLeft}
        <span>Voltar para corretoras</span>
      </Link>

      {loading ? (
        <ProducaoSkeleton label="Carregando ficha da corretora…" />
      ) : notFound ? (
        <section className="surface-card empty-state" aria-labelledby="ficha-nao-encontrada">
          <h1 id="ficha-nao-encontrada" className="empty-title">
            Corretora não encontrada
          </h1>
          <p className="empty-desc">
            Esta corretora não existe na produção ou não pertence à sua carteira.
          </p>
          <Link to="/producao/bradesco/corretoras" className="btn btn-secondary">
            Voltar para corretoras
          </Link>
        </section>
      ) : pageError || !ficha ? (
        <ProducaoErro
          mensagem={pageError ?? 'Não foi possível carregar a ficha.'}
          onRetry={() => setReloadKey((k) => k + 1)}
        />
      ) : (
        <>
          <section className="detail-header-card" aria-labelledby="ficha-corretora-nome">
            <div className="detail-header-top">
              <div className="detail-title-group">
                <div className="detail-title-row">
                  <h1 id="ficha-corretora-nome" className="page-title">
                    <NomeCorretora nome={ficha.nome} nomeBradesco={nomeBradesco} />
                  </h1>
                  {ficha.fonte_pel === 'bi_xlsx' ? (
                    <span className="bi-tag" title="Dados de PEL complementados pelo BI">
                      BI
                    </span>
                  ) : null}
                  {ficha.posicao_ranking !== null ? (
                    <span className="badge badge-warn">
                      {ficha.posicao_ranking}º no ranking visível
                      {ficha.total_ranking ? ` de ${ficha.total_ranking}` : ''}
                    </span>
                  ) : (
                    <span className="badge badge-neutral">Fora do Mapa/BI</span>
                  )}
                </div>
                <p className="page-desc mono">
                  {ficha.documento
                    ? `Documento: ${ficha.documento}`
                    : 'Documento não informado'}
                </p>
              </div>

              <Link
                to={`/corretores/${encodeURIComponent(ficha.corretor_id)}`}
                className="btn btn-secondary btn-sm"
              >
                <span>Abrir na Carteira</span>
                {IconExternalLink}
              </Link>
            </div>
          </section>

          <section className="kpi-grid-5" aria-label="Indicadores da corretora">
            <article className="kpi-card">
              <div className="kpi-label">Produção do mês (PEL)</div>
              <div
                className={`kpi-value ${(ficha.kpis.realizado_mes ?? 0) < 0 ? 'val-down' : ''}`}
              >
                {ficha.tem_pel ? formatarCurto(ficha.kpis.realizado_mes) : '—'}
              </div>
              <div className="kpi-sub">
                {ficha.kpis.pct_real_obj_mes !== null
                  ? `${ficha.kpis.pct_real_obj_mes.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% obj.`
                  : '—'}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Acumulado do ano (PEL)</div>
              <div
                className={`kpi-value ${(ficha.kpis.realizado_ano ?? 0) < 0 ? 'val-down' : ''}`}
              >
                {ficha.tem_pel ? formatarCurto(ficha.kpis.realizado_ano) : '—'}
              </div>
              <div className="kpi-sub">
                {ficha.kpis.pct_real_obj_ano !== null
                  ? `${ficha.kpis.pct_real_obj_ano.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% obj.`
                  : '—'}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Itens mês / ano</div>
              <div className="kpi-value">
                {ficha.tem_pel
                  ? `${formatarInteiro(ficha.kpis.itens_mes)} / ${formatarInteiro(ficha.kpis.itens_ano)}`
                  : '—'}
              </div>
              <div className="kpi-sub">Emissões líquidas</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                Prêmio aceito{' '}
                {ficha.kpis.competencia_pa_atual
                  ? formatarCompetencia(ficha.kpis.competencia_pa_atual)
                  : ''}
              </div>
              <div className="kpi-value">
                {ficha.tem_pa ? formatarCurto(ficha.kpis.premio_aceito_atual) : '—'}
              </div>
              <div className="kpi-sub">Última competência</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Aceito acumulado</div>
              <div className="kpi-value">
                {ficha.tem_pa ? formatarCurto(ficha.kpis.premio_aceito_acumulado) : '—'}
              </div>
              <div className="kpi-sub">
                {ficha.kpis.total_competencias_pa} competência(s)
              </div>
            </article>
          </section>

          <div className="prod-grid" style={{ marginBottom: '16px' }}>
            <section className="chart-card col-6">
              <div className="chart-card-head">
                <div>
                  <h2 className="chart-card-title">Prêmio aceito por competência</h2>
                  <p className="chart-card-sub">Auto e RE empilhados</p>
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
              {ficha.tem_pa && (evolucao?.serie.length ?? 0) > 0 ? (
                <EChart
                  option={evolucaoOption}
                  ariaLabel="Evolução mensal do prêmio aceito da corretora"
                  className="chart-box-short"
                  height={230}
                />
              ) : (
                <div className="chart-placeholder">
                  Sem prêmio aceito importado para esta corretora.
                </div>
              )}
            </section>

            <section className="chart-card col-6">
              <div className="chart-card-head">
                <div>
                  <h2 className="chart-card-title">Produção por produto</h2>
                  <p className="chart-card-sub">Acumulado do ano × Mês (PEL)</p>
                </div>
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
              </div>
              {ficha.tem_pel && ficha.por_produto.length > 0 ? (
                <>
                  <EChart
                    option={produtosOption}
                    ariaLabel="Produção da corretora por produto"
                    className="chart-box-short"
                    height={190}
                  />
                  <div className="table-scroll" style={{ marginTop: '8px' }}>
                    <table className="data-table" style={{ minWidth: 0 }}>
                      <caption className="sr-only">Detalhamento de produção por produto</caption>
                      <thead>
                        <tr>
                          <th scope="col">Produto</th>
                          <th scope="col" className="num-col">
                            Mês
                          </th>
                          <th scope="col" className="num-col">
                            Acumulado do ano
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {ficha.por_produto.map((item) => (
                          <tr key={item.produto}>
                            <td>{PRODUTO_LABEL[item.produto]}</td>
                            <td className={`num-col ${(item.mes ?? 0) < 0 ? 'val-down' : ''}`}>
                              {formatarMoeda(item.mes)}
                              {item.mes !== null ? renderFonteDiscreta(item.fonte_mes) : null}
                            </td>
                            <td className={`num-col ${(item.ano ?? 0) < 0 ? 'val-down' : ''}`}>
                              {formatarMoeda(item.ano)}
                              {item.ano !== null ? renderFonteDiscreta(item.fonte_ano) : null}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <div className="chart-placeholder">
                  Sem produção (Mapa/BI) disponível para esta corretora.
                </div>
              )}
            </section>
          </div>

          <section className="chart-card" aria-labelledby="ficha-parcelas-heading">
            <div className="chart-card-head">
              <div>
                <h2 id="ficha-parcelas-heading" className="chart-card-title">
                  Parcelas aceitas
                </h2>
                <p className="chart-card-sub">
                  {parcelas && competenciaPa
                    ? `${formatarCompetencia(competenciaPa)}${buscaAplicada ? ' (filtrado)' : ''} · ${formatarInteiro(parcelas.resumo.parcelas)} parcelas · ${formatarMoeda2(parcelas.resumo.premio_total)} · ${formatarInteiro(parcelas.resumo.apolices)} apólices`
                    : 'Sem prêmio aceito importado para esta competência'}
                </p>
              </div>

              {referencias && referencias.premio.length > 0 ? (
                <form
                  className="prod-filters-row"
                  onSubmit={handleBuscaSubmit}
                  role="search"
                  aria-label="Filtrar parcelas aceitas"
                >
                  <label htmlFor={compSelectId} className="sr-only">
                    Competência das parcelas
                  </label>
                  <select
                    id={compSelectId}
                    aria-label="Competência das parcelas"
                    className="select prod-select"
                    value={competenciaPa}
                    onChange={(e) => {
                      setCompetenciaPa(e.target.value);
                      setPagina(1);
                    }}
                  >
                    {referencias.premio
                      .slice()
                      .reverse()
                      .map((item) => (
                        <option key={item.competencia} value={item.competencia}>
                          {formatarCompetencia(item.competencia)}
                        </option>
                      ))}
                  </select>

                  <label htmlFor={buscaInputId} className="sr-only">
                    Buscar por segurado ou apólice
                  </label>
                  <input
                    id={buscaInputId}
                    type="search"
                    className="input prod-search-input"
                    placeholder="Buscar segurado ou apólice"
                    aria-label="Buscar segurado ou apólice"
                    value={buscaInput}
                    onChange={(e) => setBuscaInput(e.target.value)}
                  />
                  <button type="submit" className="btn btn-secondary btn-sm">
                    Buscar
                  </button>
                </form>
              ) : null}
            </div>

            {parcelasError ? (
              <ProducaoErro
                mensagem={parcelasError}
                onRetry={() => setParcelasReloadKey((k) => k + 1)}
              />
            ) : !competenciaPa ? (
              <div className="chart-placeholder">
                Sem prêmio aceito importado para consultar parcelas.
              </div>
            ) : parcelasLoading ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Consultando parcelas…</p>
              </div>
            ) : !parcelas || parcelas.itens.length === 0 ? (
              <div className="empty-state">
                <p className="empty-desc">
                  Nenhuma parcela encontrada para os filtros selecionados.
                </p>
              </div>
            ) : (
              <div className="table-wrap">
                <div className="table-scroll">
                  <table className="data-table">
                    <caption className="sr-only">Parcelas aceitas da corretora</caption>
                    <thead>
                      <tr>
                        <th scope="col">Apólice</th>
                        <th scope="col" className="num-col">
                          Item
                        </th>
                        <th scope="col" className="num-col">
                          Endosso
                        </th>
                        <th scope="col">Ramo</th>
                        <th scope="col" className="num-col">
                          Ramo interno
                        </th>
                        <th scope="col" className="num-col">
                          Parcela
                        </th>
                        <th scope="col">Segurado</th>
                        <th scope="col" className="num-col">
                          Prêmio
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {parcelas.itens.map((p) => (
                        <tr key={p.id}>
                          <td className="mono">{p.apolice ?? '—'}</td>
                          <td className="num-col mono">{p.item ?? '—'}</td>
                          <td className="num-col mono">{p.endosso ?? '—'}</td>
                          <td>
                            <span
                              className={
                                p.ramo === 'AUT' ? 'badge badge-success' : 'badge badge-warn'
                              }
                            >
                              {p.ramo ?? '—'}
                            </span>
                          </td>
                          <td className="num-col mono">{p.ramo_interno ?? '—'}</td>
                          <td className="num-col mono">{p.parcela ?? '—'}</td>
                          <td>{p.segurado_nome ?? '—'}</td>
                          <td className="num-col">{formatarMoeda2(p.premio)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {totalPaginas > 1 ? (
                  <div className="pagination-bar" aria-label="Paginação de parcelas">
                    <span className="tabular">
                      Total: {formatarInteiro(parcelas.total)} parcelas
                    </span>
                    <div className="pagination-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={pagina <= 1}
                        onClick={() => setPagina((prev) => Math.max(1, prev - 1))}
                      >
                        Anterior
                      </button>
                      <span className="tabular">
                        Página {pagina} de {totalPaginas}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={pagina >= totalPaginas}
                        onClick={() => setPagina((prev) => Math.min(totalPaginas, prev + 1))}
                      >
                        Próxima
                      </button>
                    </div>
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </>
      )}
    </AppShell>
  );
}
