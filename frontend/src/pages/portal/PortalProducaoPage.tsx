import { useEffect, useId, useMemo, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  formatarSeguradora,
  formatPortalRateLimitError,
  getPortalProducao,
  parsePortalDecimal,
  type PortalPeriodo,
  type PortalProducao,
} from '../../api/portal';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { formatarData } from '../../utils/documentos';
import {
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  PERIODO_LABEL,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';
import { usePortal } from './PortalContext';

const PRODUTO_COR: Record<string, string> = {
  auto: 'var(--s-auto)',
  residencial: 'var(--s-res)',
  demais_re: 'var(--s-dre)',
};

export function PortalProducaoPage() {
  useDocumentTitle('Minha produção · Portal do corretor');

  const {
    referenciasLoading,
    referenciasError,
    seguradora,
    seguradoraAtual,
    setCorretorNome,
    reloadReferencias,
    handlePortalError,
  } = usePortal();

  const [periodo, setPeriodo] = useState<PortalPeriodo>('mes');
  const [referenciaSelecionada, setReferenciaSelecionada] = useState('');
  const [dados, setDados] = useState<PortalProducao | null>(null);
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

  const temSeguradora = Boolean(seguradoraAtual && seguradora);
  const requestKey = temSeguradora
    ? `${seguradora}:${referenciaAtiva}:${periodo}:${reloadState.count}`
    : null;
  const loading = referenciasLoading || (requestKey !== null && settledKey !== requestKey);

  useEffect(() => {
    if (referenciasLoading || !temSeguradora || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getPortalProducao(
      {
        seguradora,
        referencia: referenciaAtiva || undefined,
        periodo,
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
        if (res.corretor?.nome) {
          setCorretorNome(res.corretor.nome);
        }
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (handlePortalError(error) === 'handled') return;
        if (error instanceof ApiError && error.status === 429) {
          setPageError(formatPortalRateLimitError(error));
          return;
        }
        setPageError('Não foi possível carregar sua produção agora.');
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
    referenciaAtiva,
    periodo,
    reloadState.bypass,
    setCorretorNome,
    handlePortalError,
  ]);

  const kpisPorProduto = useMemo(() => {
    const mapa = new Map((dados?.kpis ?? []).map((item) => [item.produto, item]));
    return PRODUTOS_LISTA.map((prod) => ({
      ...prod,
      kpi: mapa.get(prod.codigo) ?? null,
    }));
  }, [dados]);

  const kpiTotal = useMemo(
    () => dados?.kpis.find((item) => item.produto === 'total') ?? null,
    [dados],
  );

  const totalCalculado = useMemo(() => {
    if (!dados) return null;
    const totalDireto = parsePortalDecimal(kpiTotal?.realizado);
    if (totalDireto !== null) {
      return totalDireto;
    }
    const valores = dados.kpis
      .filter((item) => item.produto !== 'total')
      .map((item) => parsePortalDecimal(item.realizado))
      .filter((v): v is number => v !== null);
    if (valores.length === 0) return null;
    return valores.reduce((acc, v) => acc + v, 0);
  }, [dados, kpiTotal]);

  const totalPctRealObj = useMemo(
    () => parsePortalDecimal(kpiTotal?.pct_real_obj),
    [kpiTotal],
  );

  const totalObjetivo = useMemo(() => parsePortalDecimal(kpiTotal?.objetivo), [kpiTotal]);

  const totalItens = useMemo(() => {
    if (!dados) return null;
    if (kpiTotal && kpiTotal.itens !== null) {
      return kpiTotal.itens;
    }
    const itens = dados.kpis
      .filter((item) => item.produto !== 'total')
      .map((item) => item.itens)
      .filter((v): v is number => v !== null);
    if (itens.length === 0) return null;
    return itens.reduce((acc, v) => acc + v, 0);
  }, [dados, kpiTotal]);

  const semDados =
    !loading &&
    !referenciasError &&
    !pageError &&
    (!temSeguradora || !dados || (dados.kpis.length === 0 && totalCalculado === null));

  const referenciaExibida = referenciaAtiva || dados?.referencia || '';

  return (
    <div className="portal-section">
      <header className="portal-page-head">
        <div>
          <h1 className="page-title">Minha produção</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `${formatarSeguradora(seguradoraAtual.codigo)}${referenciaExibida ? ` · Referência ${formatarData(referenciaExibida)}` : ''}`
              : 'Acompanhe seus resultados de produção.'}
          </p>
        </div>
      </header>

      {temSeguradora ? (
        <div className="portal-filters" role="region" aria-label="Filtros da produção">
          <div className="seg-control portal-seg-full" role="group" aria-label="Período">
            <button
              type="button"
              className="seg-btn"
              aria-pressed={periodo === 'mes'}
              onClick={() => setPeriodo('mes')}
            >
              {PERIODO_LABEL.mes}
            </button>
            <button
              type="button"
              className="seg-btn"
              aria-pressed={periodo === 'ano'}
              onClick={() => setPeriodo('ano')}
            >
              {PERIODO_LABEL.ano}
            </button>
          </div>

          {referenciasMapa.length > 0 ? (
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
        <ProducaoSkeleton label="Carregando sua produção…" />
      ) : semDados || !dados ? (
        <ProducaoVazio
          titulo="Sua produção ainda não foi carregada"
          descricao="Assim que a assessoria publicar os relatórios da seguradora, seus números aparecerão aqui."
        />
      ) : (
        <>
          <section className="portal-kpi-hero-grid portal-producao-total" aria-label="Resumo da produção">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                <span>Total · {PERIODO_LABEL[periodo]}</span>
              </div>
              <div className={`kpi-value ${(totalCalculado ?? 0) < 0 ? 'val-down' : ''}`}>
                {formatarMoeda(totalCalculado)}
              </div>
              <div className="kpi-sub">
                {totalPctRealObj !== null
                  ? `${formatarPctPontos(totalPctRealObj)} do objetivo${totalItens !== null ? ` · ${formatarInteiro(totalItens)} itens` : ''}`
                  : totalObjetivo !== null
                    ? `Objetivo: ${formatarMoeda(totalObjetivo)}${totalItens !== null ? ` · ${formatarInteiro(totalItens)} itens` : ''}`
                    : totalItens !== null
                      ? `${formatarInteiro(totalItens)} itens`
                      : (dados.corretor?.nome ?? '—')}
              </div>
            </article>
          </section>

          <section className="portal-produto-grid" aria-label="Produção por produto">
            {kpisPorProduto.map(({ codigo, kpi }) => {
              const realizado = parsePortalDecimal(kpi?.realizado);
              const pctRealObj = parsePortalDecimal(kpi?.pct_real_obj);
              const objetivo = parsePortalDecimal(kpi?.objetivo);
              return (
                <article key={codigo} className="kpi-card portal-produto-card">
                  <div className="kpi-label">
                    <span className="portal-produto-badge">
                      <span
                        className="chart-legend-swatch"
                        style={{ background: PRODUTO_COR[codigo] }}
                        aria-hidden="true"
                      />
                      <span>{PRODUTO_LABEL[codigo]}</span>
                    </span>
                  </div>
                  <div className={`kpi-value ${(realizado ?? 0) < 0 ? 'val-down' : ''}`}>
                    {formatarMoeda(realizado)}
                  </div>
                  <div className="kpi-sub">
                    {pctRealObj !== null
                      ? `${formatarPctPontos(pctRealObj)} obj.`
                      : objetivo !== null
                        ? `Obj. ${formatarMoeda(objetivo)}`
                        : '—'}
                    {kpi?.itens !== null && kpi?.itens !== undefined
                      ? ` · ${formatarInteiro(kpi.itens)} itens`
                      : ''}
                  </div>
                </article>
              );
            })}
          </section>
        </>
      )}
    </div>
  );
}
