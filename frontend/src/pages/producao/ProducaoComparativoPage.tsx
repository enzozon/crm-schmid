import { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { format, type ECElementEvent, type EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../../api/client';
import {
  downloadComparativoCsv,
  getComparativoProducao,
  getReferenciasProducao,
  type ComparativoProducao,
  type LinhaComparativo,
  type ModoComparativo,
  type ProdutoProducao,
  type ReferenciasProducao,
  type StatusComparativo,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconDownload } from '../../components/Icons';
import { EChart } from '../../components/producao/EChart';
import { NomeCorretora } from '../../components/producao/NomeCorretora';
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
import { Link, useRouter } from '../../router';
import { formatarData } from '../../utils/documentos';
import {
  formatarCurto,
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  podeImportarProducao,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
  STATUS_COMPARATIVO_LABEL,
} from '../../utils/producaoFormat';

type CompSortCol =
  | 'nome'
  | 'valor_anterior_cheio'
  | 'valor_base'
  | 'valor_atual'
  | 'diferenca'
  | 'variacao_pct'
  | 'itens_atual'
  | 'status';

function statusBadge(status: StatusComparativo | null, anoAtual: number) {
  if (!status || status === 'indisponivel') {
    return <span className="badge badge-neutral">Base indisponível</span>;
  }
  if (status === 'cresceu') {
    return <span className="badge badge-success">▲ Cresceu</span>;
  }
  if (status === 'caiu') {
    return <span className="badge badge-error">▼ Caiu</span>;
  }
  if (status === 'nova') {
    return <span className="badge badge-warn">Nova em {anoAtual}</span>;
  }
  return <span className="badge badge-neutral">Parou em {anoAtual}</span>;
}

/** De onde veio a base do ano anterior (spec 007): % oficial, corte real ou estimativa. */
function rotuloBase(dados: ComparativoProducao): string {
  const parteOficial = dados.usa_crescimento_oficial ? '% oficial do Mapa/BI + ' : '';
  switch (dados.base_fonte) {
    case 'crescimento_oficial':
      return 'Pela % de crescimento oficial do Mapa/BI';
    case 'corte_equivalente':
      return `${parteOficial}Corte real de ${dados.base_referencia ? formatarData(dados.base_referencia) : '—'}`;
    case 'estimativa':
      return `${parteOficial}Estimada: corte de ${
        dados.base_referencia ? formatarData(dados.base_referencia) : '—'
      } × ${formatarPctPontos((dados.fator_estimativa ?? 0) * 100)} do ano decorrido`;
    case 'ultima_oficial':
      return `Estimada: última % oficial (${
        dados.base_referencia ? formatarData(dados.base_referencia) : '—'
      }) + dias úteis de ${dados.ano_anterior}`;
    case 'ano_cheio':
      return dados.base_referencia
        ? `BI até ${formatarData(dados.base_referencia)}`
        : `Mapa de 31/12/${dados.ano_anterior}`;
    default:
      return 'Base indisponível';
  }
}

// spec 007: o gráfico usa a base do grupo por produto quando disponível.
function rotuloFonteProduto(itens: ComparativoProducao['por_produto']): string {
  const grupo = itens.filter((item) => item.fonte === 'grupo');
  if (grupo.length === itens.length) return 'Total do grupo por produto';
  if (grupo.length === 0) return 'Recorte comparável: corretoras com base nos dois anos';
  const nomes = grupo.map((item) => PRODUTO_LABEL[item.produto]).join(', ');
  return `Total do grupo (${nomes}). Outros produtos pelo recorte comparável.`;
}

export function ProducaoComparativoPage() {
  useDocumentTitle('Produção · Bradesco · Comparativo 2025×2026');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canImport = podeImportarProducao(user?.papel);

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [refsLoaded, setRefsLoaded] = useState(false);

  const [modo, setModo] = useState<ModoComparativo>('proporcional');
  const [referenciaEscolhida, setReferenciaEscolhida] = useState('');
  const [produto, setProduto] = useState<ProdutoProducao | ''>('');
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [sortCol, setSortCol] = useState<CompSortCol>('diferenca');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [reloadKey, setReloadKey] = useState(0);

  const [dados, setDados] = useState<ComparativoProducao | null>(null);
  const [baseAusente, setBaseAusente] = useState(false);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [csvLoading, setCsvLoading] = useState(false);
  const [csvError, setCsvError] = useState<string | null>(null);

  const buscaInputId = useId();
  const refSelectId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const trimmed = buscaInput.trim();
    if (trimmed === buscaAplicada) return;
    const timer = window.setTimeout(() => setBuscaAplicada(trimmed), 200);
    return () => window.clearTimeout(timer);
  }, [buscaInput, buscaAplicada]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getReferenciasProducao(controller.signal)
      .then((data) => {
        if (!active) return;
        setReferencias(data);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar as referências da produção.');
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

  const referenciasPel = useMemo(() => listarReferenciasPel(referencias), [referencias]);
  const referenciaAtiva = referenciasPel.includes(referenciaEscolhida)
    ? referenciaEscolhida
    : referencias?.atual?.referencia;
  const temReferencia = Boolean(referencias?.atual);

  const requestKey = temReferencia
    ? JSON.stringify({ referenciaAtiva, modo, produto, buscaAplicada, reloadKey })
    : null;
  const loading = !refsLoaded || (temReferencia && settledKey !== requestKey);

  useEffect(() => {
    if (!refsLoaded || !temReferencia || !requestKey) return;

    let active = true;
    const controller = new AbortController();

    getComparativoProducao(
      {
        referencia: referenciaAtiva,
        modo,
        produto: produto || undefined,
        busca: buscaAplicada || undefined,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return;
        setDados(res);
        setBaseAusente(false);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 409) {
            setBaseAusente(true);
            setDados(null);
            setPageError(null);
            return;
          }
        }
        setPageError('Não foi possível carregar o comparativo anual.');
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
    temReferencia,
    requestKey,
    referenciaAtiva,
    modo,
    produto,
    buscaAplicada,
    handleUnauthorized,
  ]);

  const handleSort = (col: CompSortCol) => {
    if (sortCol === col) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortCol(col);
      setSortDir(col === 'nome' || col === 'status' ? 'asc' : 'desc');
    }
  };

  const handleExportCsv = async () => {
    setCsvError(null);
    setCsvLoading(true);
    try {
      await downloadComparativoCsv({
        referencia: referenciaAtiva,
        modo,
        produto: produto || undefined,
        busca: buscaAplicada || undefined,
      });
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setCsvError('Não foi possível exportar o CSV do comparativo.');
    } finally {
      setCsvLoading(false);
    }
  };

  const linhasOrdenadas = useMemo<LinhaComparativo[]>(() => {
    if (!dados) return [];
    const dir = sortDir === 'asc' ? 1 : -1;
    return [...dados.linhas].sort((a, b) => {
      if (sortCol === 'nome') {
        return a.nome.localeCompare(b.nome, 'pt-BR') * dir;
      }
      if (sortCol === 'status') {
        const sa = a.status ? STATUS_COMPARATIVO_LABEL[a.status] : '';
        const sb = b.status ? STATUS_COMPARATIVO_LABEL[b.status] : '';
        return sa.localeCompare(sb, 'pt-BR') * dir;
      }
      const va = a[sortCol] ?? -1e15;
      const vb = b[sortCol] ?? -1e15;
      return (va - vb) * dir;
    });
  }, [dados, sortCol, sortDir]);

  const palette = getChartPalette();

  const porProdutoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const itens = dados?.por_produto ?? [];
    const anoAnt = String(dados?.ano_anterior ?? 2025);
    const anoAtu = String(dados?.ano_atual ?? 2026);

    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 30, bottom: 6, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'category',
        data: itens.map((item) => PRODUTO_LABEL[item.produto]),
        ...axis,
      },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: anoAnt,
          type: 'bar',
          barGap: '12%',
          barMaxWidth: 42,
          data: itens.map((item) => item.valor_base ?? 0),
          itemStyle: { color: palette.base, borderRadius: [4, 4, 0, 0] },
        },
        {
          name: anoAtu,
          type: 'bar',
          barMaxWidth: 42,
          data: itens.map((item) => item.valor_atual),
          itemStyle: { color: palette.gold, borderRadius: [4, 4, 0, 0] },
          label: {
            show: true,
            position: 'top',
            fontWeight: 700,
            color: palette.fg,
            fontSize: 11.5,
            formatter: (q: { dataIndex: number }) => {
              const row = itens[q.dataIndex];
              if (!row || row.variacao_pct === null) return '';
              return formatarPctPontos(row.variacao_pct, 0, true);
            },
          },
        },
      ],
    };
  }, [palette, dados]);

  const altasQuedas = useMemo(() => dados?.altas_quedas ?? [], [dados]);

  const variacaoOption = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    return {
      animationDuration: 300,
      grid: { left: 8, right: 74, top: 8, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const first = arr[0] as { dataIndex?: number } | undefined;
          const row = first?.dataIndex !== undefined ? altasQuedas[first.dataIndex] : undefined;
          if (!row) return '';
          return `<b>${format.encodeHTML(row.nome)}</b><br>Atual: ${formatarMoeda(row.valor_atual)}<br>Base: ${formatarMoeda(row.valor_base)}${row.base_estimada ? ' (estimada)' : ''}<br>Diferença: <b>${formatarMoeda(row.diferenca)}</b>`;
        },
      },
      xAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      yAxis: {
        type: 'category',
        data: altasQuedas.map((item) => item.nome),
        inverse: true,
        ...axis,
        axisLabel: { ...axis.axisLabel, width: 190, overflow: 'truncate' },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 16,
          data: altasQuedas.map((item) => ({
            value: item.diferenca,
            corretorId: item.corretor_id,
            itemStyle: {
              color: item.diferenca >= 0 ? palette.good : palette.bad,
              borderRadius: item.diferenca >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
            },
          })),
          label: {
            show: true,
            position: 'right',
            color: palette.fg2,
            fontSize: 11,
            formatter: (q: { value?: number }) => {
              const v = q.value ?? 0;
              return `${v >= 0 ? '+' : '−'}${formatarCurto(Math.abs(v))}`;
            },
          },
        },
      ],
    };
  }, [palette, altasQuedas]);

  const handleVariacaoClick = useCallback(
    (params: ECElementEvent) => {
      const idx = params.dataIndex;
      if (typeof idx === 'number') {
        const id = altasQuedas[idx]?.corretor_id;
        if (id) {
          navigate(`/producao/bradesco/corretoras/${encodeURIComponent(id)}`);
        }
      }
    },
    [altasQuedas, navigate],
  );

  const ariaSort = (col: CompSortCol): 'ascending' | 'descending' | 'none' => {
    if (sortCol !== col) return 'none';
    return sortDir === 'asc' ? 'ascending' : 'descending';
  };

  const sortIcon = (col: CompSortCol) => {
    if (sortCol !== col) return '';
    return sortDir === 'asc' ? ' ▲' : ' ▼';
  };

  const hasActiveFilters = Boolean(produto || buscaAplicada);
  const anoAnterior = dados?.ano_anterior ?? Number(referenciaAtiva?.slice(0, 4)) - 1;
  const permiteAnoCheio =
    dados?.permite_ano_cheio ??
    (referencias?.mapa.some((ref) => ref.referencia === `${anoAnterior}-12-31`) ||
      // spec 007: BI com corte a partir de 30/12 vale como ano fechado
      referencias?.bi.some(
        (ref) =>
          ref.referencia >= `${anoAnterior}-12-30` && ref.referencia <= `${anoAnterior}-12-31`,
      ));
  // "2025 ano cheio · BI até 30/12/2025" quando a base do ano cheio é um BI
  const rotuloAnoCheio =
    dados?.base_fonte === 'ano_cheio' && dados.base_referencia
      ? `ano cheio · BI até ${formatarData(dados.base_referencia)}`
      : 'ano cheio';

  const atualizadoAte = dados?.referencia ?? referencias?.atual?.referencia ?? null;
  const temBaseEstimada = Boolean(dados?.linhas.some((l) => l.base_estimada));
  const temBaseIndisponivel = Boolean(
    dados && (dados.contagens.indisponivel > 0 || dados.linhas.some((l) => l.base_indisponivel)),
  );

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={refsLoaded ? atualizadoAte : undefined} />

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {csvError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '12px' }}>
          <span>{csvError}</span>
        </div>
      ) : null}

      {loading ? (
        <ProducaoSkeleton label="Carregando comparativo 2025 × 2026…" />
      ) : !temReferencia ? (
        <ProducaoVazio
          titulo="Nenhuma produção importada"
          descricao={
            canImport
              ? 'Importe o Mapa de Produção (PDF) para comparar o desempenho ano contra ano.'
              : 'Aguarde a importação dos relatórios pelo gestor ou administrativo.'
          }
          mostrarCtaImportar={canImport}
        />
      ) : baseAusente ? (
        <ProducaoVazio
          titulo="Falta a base do ano anterior"
          descricao={
            canImport
              ? 'Para gerar o comparativo, importe um Mapa de Produção com % de crescimento oficial ou o snapshot fechado de 31/12 do ano anterior.'
              : 'A base do ano anterior ainda não foi importada pelo gestor ou administrativo.'
          }
          mostrarCtaImportar={canImport}
        />
      ) : dados && dados.linhas.length > 0 ? (
        <>
          <section className="hero-banner" aria-labelledby="comp-heading">
            <div className="hero-inner">
              <div>
                <div className="hero-eyebrow">
                  <span className="hero-eyebrow-dot" aria-hidden="true" />
                  <span>
                    Crescimento ano contra ano ·{' '}
                    {dados.escopo === 'carteira' ? 'Sua carteira' : 'Assessoria'}
                  </span>
                </div>
                <h1 id="comp-heading" className="hero-title">
                  Comparativo {dados.ano_anterior} × {dados.ano_atual}
                </h1>
                <p className="hero-subtitle">
                  Referência {formatarData(dados.referencia)}.{' '}
                  {dados.kpis.pct_atingido_ano_anterior !== null
                    ? `Já corresponde a ${formatarPctPontos(dados.kpis.pct_atingido_ano_anterior)} do ano cheio de ${dados.ano_anterior}.`
                    : dados.nota_metodo}
                </p>
              </div>

              <div className="prod-hero-stats">
                <div className="prod-hero-stat">
                  <b className="val-up">{formatarInteiro(dados.contagens.cresceu)}</b>
                  <span>cresceram</span>
                </div>
                <div className="prod-hero-stat">
                  <b className="val-down">{formatarInteiro(dados.contagens.caiu)}</b>
                  <span>caíram</span>
                </div>
                <div className="prod-hero-stat">
                  <b>{formatarInteiro(dados.contagens.nova)}</b>
                  <span>novas em {dados.ano_atual}</span>
                </div>
                <div className="prod-hero-stat">
                  <b>{formatarInteiro(dados.contagens.parou)}</b>
                  <span>pararam em {dados.ano_atual}</span>
                </div>
                {dados.contagens.indisponivel > 0 ? (
                  <div className="prod-hero-stat">
                    <b>{formatarInteiro(dados.contagens.indisponivel)}</b>
                    <span>base indisponível</span>
                  </div>
                ) : null}
              </div>
            </div>
          </section>
        </>
      ) : null}

      {temReferencia ? (
        <div className="prod-filters" role="region" aria-label="Filtros do comparativo">
          <div className="prod-filters-row">
            <SeletorReferencia
              id={refSelectId}
              referencias={referenciasPel}
              valor={referenciaAtiva ?? ''}
              onChange={setReferenciaEscolhida}
            />

            <div className="seg-control" role="group" aria-label="Modo de comparação">
              <button
                type="button"
                className="seg-btn"
                aria-pressed={modo === 'proporcional'}
                onClick={() => setModo('proporcional')}
              >
                Mesmo período (proporcional)
              </button>
              <button
                type="button"
                className="seg-btn"
                aria-pressed={modo === 'ano_cheio'}
                disabled={!permiteAnoCheio}
                title={
                  permiteAnoCheio
                    ? undefined
                    : `Requer o Mapa de Produção de 31/12/${anoAnterior} ou um BI com corte a partir de 30/12/${anoAnterior}`
                }
                onClick={() => setModo('ano_cheio')}
              >
                {anoAnterior} ano cheio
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

            <label htmlFor={buscaInputId} className="sr-only">
              Buscar corretora no comparativo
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

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={csvLoading || loading || !dados}
              onClick={handleExportCsv}
            >
              {IconDownload}
              <span>{csvLoading ? 'Exportando…' : 'Exportar CSV'}</span>
            </button>
          </div>

          {dados && !loading ? <p className="chart-note">{dados.nota_metodo}</p> : null}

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
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setProduto('');
                  setBuscaInput('');
                  setBuscaAplicada('');
                }}
              >
                Limpar filtros
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {!loading &&
      !baseAusente &&
      dados &&
      (dados.linhas.length > 0 || dados.kpis.realizado_atual_fonte === 'grupo') ? (
        <>
          <section className="kpi-grid" aria-label="Indicadores do comparativo">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                {dados.ano_atual} até {formatarData(dados.referencia)} · PEL
              </div>
              <div className="kpi-value" title={formatarMoeda(dados.kpis.realizado_atual)}>
                {formatarCurto(dados.kpis.realizado_atual)}
              </div>
              <div className="kpi-sub">
                {dados.kpis.realizado_atual_fonte === 'grupo'
                  ? `Total do grupo: ${formatarMoeda(dados.kpis.realizado_atual)}`
                  : `Soma das corretoras: ${formatarMoeda(dados.kpis.realizado_atual)}`}
              </div>
              <div className="kpi-sub">
                {dados.kpis.variacao_pct !== null ? (
                  <span className={dados.kpis.variacao_pct >= 0 ? 'val-up' : 'val-down'}>
                    {dados.kpis.variacao_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(dados.kpis.variacao_pct, 1, true)} contra{' '}
                    {modo === 'ano_cheio' ? 'o ano todo' : 'o mesmo período'}
                    {dados.kpis.variacao_fonte === 'grupo'
                      ? ' (total do grupo)'
                      : dados.kpis.variacao_fonte === 'comparaveis'
                        ? ` (mesmas corretoras · só corretoras comparáveis: ${formatarInteiro(dados.kpis.comparaveis_qtd)})`
                        : ''}
                  </span>
                ) : (
                  'Sem variação calculada'
                )}
              </div>
              {dados.kpis.variacao_fonte === 'grupo' &&
              dados.kpis.comparaveis_variacao_pct !== null ? (
                <div
                  className="kpi-sub"
                  title={`${formatarMoeda(dados.kpis.comparaveis_atual)} contra ${formatarMoeda(dados.kpis.comparaveis_base)}`}
                >
                  Mesmas corretoras ({formatarInteiro(dados.kpis.comparaveis_qtd)}):{' '}
                  <span
                    className={
                      dados.kpis.comparaveis_variacao_pct >= 0 ? 'val-up' : 'val-down'
                    }
                  >
                    {dados.kpis.comparaveis_variacao_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(dados.kpis.comparaveis_variacao_pct, 1, true)}
                  </span>
                </div>
              ) : null}
              {dados.kpis.variacao_estimada ? (
                <div className="kpi-sub">
                  <span className="badge badge-warn">Estimativa</span> {rotuloBase(dados)}
                </div>
              ) : null}
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                {dados.ano_anterior} {modo === 'ano_cheio' ? rotuloAnoCheio : 'mesmo período'}
              </div>
              <div className="kpi-value">{formatarCurto(dados.kpis.realizado_base)}</div>
              <div className="kpi-sub">
                {dados.kpis.realizado_ano_anterior_cheio !== null
                  ? `Ano cheio: ${formatarCurto(dados.kpis.realizado_ano_anterior_cheio)}`
                  : rotuloBase(dados)}
              </div>
              {dados.kpis.realizado_ano_anterior_cheio !== null &&
              dados.base_fonte === 'corte_equivalente' &&
              dados.usa_crescimento_oficial ? (
                <div className="kpi-sub">{rotuloBase(dados)}</div>
              ) : null}
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Mês atual × mesmo mês</div>
              <div className="kpi-value">{formatarCurto(dados.kpis.realizado_mes_atual)}</div>
              <div className="kpi-sub">
                {dados.kpis.variacao_mes_pct !== null ? (
                  <span className={dados.kpis.variacao_mes_pct >= 0 ? 'val-up' : 'val-down'}>
                    {dados.kpis.variacao_mes_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(Math.abs(dados.kpis.variacao_mes_pct))} no mesmo mês
                  </span>
                ) : (
                  '—'
                )}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Itens {dados.ano_atual}</div>
              <div className="kpi-value">{formatarInteiro(dados.kpis.itens_atual)}</div>
              <div className="kpi-sub">
                {dados.kpis.variacao_itens_pct !== null && dados.kpis.itens_base !== null ? (
                  <span className={dados.kpis.variacao_itens_pct >= 0 ? 'val-up' : 'val-down'}>
                    {dados.kpis.variacao_itens_pct >= 0 ? '▲' : '▼'}{' '}
                    {formatarPctPontos(Math.abs(dados.kpis.variacao_itens_pct))} contra{' '}
                    {formatarInteiro(dados.kpis.itens_base)}
                  </span>
                ) : (
                  '—'
                )}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">% do objetivo {dados.ano_atual}</div>
              <div className="kpi-value">
                {formatarPctPontos(dados.kpis.pct_real_obj_atual)}
              </div>
              <div className="kpi-progress" aria-hidden="true">
                <span
                  className="kpi-progress-fill"
                  style={{
                    width: `${Math.max(0, Math.min(100, dados.kpis.pct_real_obj_atual ?? 0))}%`,
                  }}
                />
              </div>
              <div className="kpi-sub">
                Mês: {formatarPctPontos(dados.kpis.pct_real_obj_mes)}
                {dados.kpis.pct_real_obj_anterior !== null
                  ? ` · ${dados.ano_anterior}: ${formatarPctPontos(dados.kpis.pct_real_obj_anterior)}`
                  : ''}
              </div>
            </article>
          </section>
        </>
      ) : null}

      {loading || baseAusente || !dados ? null : dados.linhas.length === 0 ? (
        <ProducaoVazio
          titulo="Nenhuma corretora no recorte"
          descricao="Ajuste os filtros para consultar outras corretoras."
        />
      ) : (
        <>
          <div className="prod-grid" style={{ marginBottom: '16px' }}>
            <section className="chart-card col-5">
              <div>
                <h2 className="chart-card-title">Por produto</h2>
                <p className="chart-card-sub">
                  {dados.ano_anterior} {modo === 'ano_cheio' ? rotuloAnoCheio : 'mesmo período'} ×{' '}
                  {dados.ano_atual}
                </p>
                {dados.por_produto.length > 0 ? (
                  <p className="chart-card-sub">{rotuloFonteProduto(dados.por_produto)}</p>
                ) : null}
              </div>
              <div className="chart-legend">
                <span className="chart-legend-item">
                  <span
                    className="chart-legend-swatch"
                    style={{ background: 'var(--s-base)' }}
                    aria-hidden="true"
                  />
                  <span>{dados.ano_anterior}</span>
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
              <EChart
                option={porProdutoOption}
                ariaLabel="Comparativo por produto"
                height={290}
              />
            </section>

            <section className="chart-card col-7">
              <div>
                <h2 className="chart-card-title">Maiores altas e quedas</h2>
                <p className="chart-card-sub">
                  Diferença em R$ de {dados.ano_atual} contra {dados.ano_anterior}. Clique para
                  abrir a ficha.
                </p>
              </div>
              {altasQuedas.length > 0 ? (
                <EChart
                  option={variacaoOption}
                  ariaLabel="Maiores altas e quedas em reais"
                  className="chart-box-tall"
                  height={Math.max(290, altasQuedas.length * 24 + 32)}
                  onPointClick={handleVariacaoClick}
                />
              ) : (
                <div className="chart-placeholder">
                  Sem variações disponíveis para os filtros selecionados.
                </div>
              )}
            </section>
          </div>

          <section className="chart-card">
            <div className="chart-card-head">
              <div>
                <h2 className="chart-card-title">
                  Corretoras: {dados.ano_anterior} × {dados.ano_atual}
                </h2>
                <p className="chart-card-sub">
                  Ordene pelo cabeçalho.
                  {temBaseEstimada ? ' * Base estimada proporcionalmente.' : ''}
                  {temBaseIndisponivel
                    ? ' — Base indisponível (fora dos KPIs de crescimento).'
                    : ''}
                </p>
              </div>
            </div>

            <div className="table-wrap">
              <div className="table-scroll">
                <table className="data-table">
                  <caption className="sr-only">
                    Comparativo por corretora {dados.ano_anterior} × {dados.ano_atual}
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col" aria-sort={ariaSort('nome')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('nome')}
                        >
                          Corretora{sortIcon('nome')}
                        </button>
                      </th>
                      {dados.permite_ano_cheio ? (
                        <th
                          scope="col"
                          className="num-col"
                          aria-sort={ariaSort('valor_anterior_cheio')}
                        >
                          <button
                            type="button"
                            className="th-sort-btn"
                            onClick={() => handleSort('valor_anterior_cheio')}
                          >
                            {dados.ano_anterior} ano{sortIcon('valor_anterior_cheio')}
                          </button>
                        </th>
                      ) : null}
                      <th scope="col" className="num-col" aria-sort={ariaSort('valor_base')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('valor_base')}
                        >
                          {dados.ano_anterior}{' '}
                          {modo === 'ano_cheio' ? 'ano' : 'mesmo período'}
                          {sortIcon('valor_base')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('valor_atual')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('valor_atual')}
                        >
                          {dados.ano_atual} acumulado{sortIcon('valor_atual')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('diferenca')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('diferenca')}
                        >
                          Diferença{sortIcon('diferenca')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('variacao_pct')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('variacao_pct')}
                        >
                          Variação{sortIcon('variacao_pct')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('itens_atual')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('itens_atual')}
                        >
                          Itens {dados.ano_atual}
                          {sortIcon('itens_atual')}
                        </button>
                      </th>
                      <th scope="col" aria-sort={ariaSort('status')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('status')}
                        >
                          Situação{sortIcon('status')}
                        </button>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {linhasOrdenadas.map((linha, idx) => (
                      <tr
                        key={`${linha.chave_origem}-${linha.corretor_id ?? idx}`}
                        className={linha.corretor_id ? 'clickable-row' : undefined}
                        onClick={() => {
                          if (linha.corretor_id) {
                            navigate(
                              `/producao/bradesco/corretoras/${encodeURIComponent(linha.corretor_id)}`,
                            );
                          }
                        }}
                      >
                        <td className="corretor-col">
                          {linha.corretor_id ? (
                            <Link
                              to={`/producao/bradesco/corretoras/${encodeURIComponent(linha.corretor_id)}`}
                              className="corretor-link"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <NomeCorretora
                                nome={linha.nome}
                                nomeBradesco={linha.nome_bradesco}
                              />
                            </Link>
                          ) : (
                            <NomeCorretora
                              nome={linha.nome}
                              nomeBradesco={linha.nome_bradesco}
                            />
                          )}
                        </td>
                        {dados.permite_ano_cheio ? (
                          <td className="num-col">
                            {formatarMoeda(linha.valor_anterior_cheio)}
                          </td>
                        ) : null}
                        <td className="num-col">
                          {linha.base_indisponivel ? (
                            <span title="Base indisponível (crescimento ≤ −100%)">—</span>
                          ) : linha.valor_base !== null ? (
                            <>
                              {formatarMoeda(linha.valor_base)}
                              {linha.base_estimada ? (
                                <span title="Base estimada proporcionalmente">*</span>
                              ) : null}
                            </>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="num-col">
                          <strong>{formatarMoeda(linha.valor_atual)}</strong>
                        </td>
                        <td
                          className={`num-col ${
                            linha.base_indisponivel || linha.diferenca === null
                              ? ''
                              : linha.diferenca >= 0
                                ? 'val-up'
                                : 'val-down'
                          }`}
                        >
                          {linha.base_indisponivel ? '—' : formatarMoeda(linha.diferenca)}
                        </td>
                        <td
                          className={`num-col ${
                            linha.base_indisponivel || linha.variacao_pct === null
                              ? ''
                              : linha.variacao_pct >= 0
                                ? 'val-up'
                                : 'val-down'
                          }`}
                        >
                          {linha.base_indisponivel
                            ? '—'
                            : formatarPctPontos(linha.variacao_pct, 1, true)}
                        </td>
                        <td className="num-col">{formatarInteiro(linha.itens_atual)}</td>
                        <td>
                          {statusBadge(
                            linha.base_indisponivel ? 'indisponivel' : linha.status,
                            dados.ano_atual,
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        </>
      )}
    </AppShell>
  );
}
