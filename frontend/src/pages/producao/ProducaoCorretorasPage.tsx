import { useCallback, useEffect, useId, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  downloadCorretorasCsv,
  getReferenciasProducao,
  listCorretorasProducao,
  type LinhaCorretora,
  type ListaCorretorasProducao,
  type ProdutoProducao,
  type ReferenciasProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconDownload, IconWarning } from '../../components/Icons';
import { NomeCorretora } from '../../components/producao/NomeCorretora';
import { usePeriodoProducaoUrl } from '../../components/producao/periodoProducao';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { Sparkline } from '../../components/producao/Sparkline';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  formatarCompetencia,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  podeImportarProducao,
  PRODUTO_LABEL,
  PRODUTOS_LISTA,
} from '../../utils/producaoFormat';

type SortColumn =
  | 'nome'
  | 'auto'
  | 'residencial'
  | 'demais_re'
  | 'total'
  | 'itens'
  | 'pct_obj'
  | 'premio_aceito'
  | 'premio_aceito_ano';

type SortDir = 'asc' | 'desc';

function statusBadge(linha: LinhaCorretora) {
  if (linha.status === 'negativa') {
    return <span className="badge badge-error">▼ Negativa</span>;
  }
  if (linha.status === 'nao_vinculada') {
    return <span className="badge badge-warn">Não vinculada</span>;
  }
  if (linha.status === 'fora_pel') {
    return <span className="badge badge-neutral">Fora do Mapa/BI</span>;
  }
  if (linha.status === 'sem_mes') {
    return <span className="badge badge-info">Sem produção no mês</span>;
  }
  return <span className="badge badge-success">Ativa</span>;
}

export function ProducaoCorretorasPage() {
  useDocumentTitle('Produção · Bradesco · Corretoras');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canImport = podeImportarProducao(user?.papel);

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [refsLoaded, setRefsLoaded] = useState(false);

  const [periodo, setPeriodo] = usePeriodoProducaoUrl();
  const [produto, setProduto] = useState<ProdutoProducao | ''>('');
  const [competenciaPa, setCompetenciaPa] = useState('');
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [sortCol, setSortCol] = useState<SortColumn>('total');
  const [sortDir, setSortDir] = useState<SortDir>('desc');
  const [reloadKey, setReloadKey] = useState(0);

  const [dados, setDados] = useState<ListaCorretorasProducao | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [csvLoading, setCsvLoading] = useState(false);
  const [csvError, setCsvError] = useState<string | null>(null);

  const compSelectId = useId();
  const buscaInputId = useId();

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

  const temSnapshot = Boolean(
    referencias && (referencias.atual !== null || referencias.premio.length > 0),
  );
  const referenciaAtiva = referencias?.atual?.referencia;
  const competenciaPadrao = referencias?.premio[0]?.competencia ?? '';
  const ordemParam = `${sortCol}:${sortDir}`;

  const requestKey = temSnapshot
    ? JSON.stringify({
        referenciaAtiva,
        periodo,
        produto,
        competenciaPa,
        buscaAplicada,
        ordemParam,
        reloadKey,
      })
    : null;

  const loading = !refsLoaded || (temSnapshot && settledKey !== requestKey);

  useEffect(() => {
    if (!refsLoaded || !temSnapshot || !requestKey) return;

    let active = true;
    const controller = new AbortController();

    listCorretorasProducao(
      {
        referencia: referenciaAtiva,
        periodo,
        produto: produto || undefined,
        competencia_pa: competenciaPa || undefined,
        busca: buscaAplicada || undefined,
        ordem: ordemParam,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return;
        setDados(res);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar a tabela de corretoras.');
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
    ordemParam,
    handleUnauthorized,
  ]);

  const handleSort = (col: SortColumn) => {
    if (sortCol === col) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortCol(col);
      setSortDir(col === 'nome' ? 'asc' : 'desc');
    }
  };

  const handleExportCsv = async () => {
    setCsvError(null);
    setCsvLoading(true);
    try {
      await downloadCorretorasCsv({
        referencia: referenciaAtiva,
        periodo,
        produto: produto || undefined,
        competencia_pa: competenciaPa || undefined,
        busca: buscaAplicada || undefined,
        ordem: ordemParam,
      });
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setCsvError('Não foi possível exportar o CSV agora. Tente novamente.');
    } finally {
      setCsvLoading(false);
    }
  };

  const clearFilters = () => {
    setProduto('');
    setBuscaInput('');
    setBuscaAplicada('');
    setCompetenciaPa(competenciaPadrao);
  };

  const hasActiveFilters = Boolean(
    produto || buscaAplicada || (competenciaPa && competenciaPa !== competenciaPadrao),
  );

  const ariaSort = (col: SortColumn): 'ascending' | 'descending' | 'none' => {
    if (sortCol !== col) return 'none';
    return sortDir === 'asc' ? 'ascending' : 'descending';
  };

  const sortIcon = (col: SortColumn) => {
    if (sortCol !== col) return '';
    return sortDir === 'asc' ? ' ▲' : ' ▼';
  };

  const atualizadoAte = dados?.referencia ?? referencias?.atual?.referencia ?? null;
  const usaPctGrupoBi = Boolean(dados?.usa_pct_grupo_bi);
  const compHeader = dados?.competencia_pa
    ? `Aceito ${formatarCompetencia(dados.competencia_pa)}`
    : 'Aceito';

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={refsLoaded ? atualizadoAte : undefined} />

      <div className="page-header">
        <div>
          <h1 className="page-title">Corretoras na produção</h1>
          <p className="page-desc">
            Ordene por qualquer coluna numérica ou nome. Clique em uma corretora vinculada para
            abrir a ficha detalhada.
          </p>
        </div>

        {temSnapshot ? (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={csvLoading}
            onClick={handleExportCsv}
          >
            {IconDownload}
            <span>{csvLoading ? 'Exportando…' : 'Exportar CSV'}</span>
          </button>
        ) : null}
      </div>

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {csvError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '12px' }}>
          <span>{csvError}</span>
        </div>
      ) : null}

      {loading ? (
        <ProducaoSkeleton label="Carregando corretoras na produção…" />
      ) : !temSnapshot ? (
        <ProducaoVazio
          titulo="Nenhuma produção importada"
          descricao={
            canImport
              ? 'Importe os arquivos da seguradora para consultar o detalhamento por corretora.'
              : 'Aguarde a importação dos relatórios pelo gestor ou administrativo.'
          }
          mostrarCtaImportar={canImport}
        />
      ) : (
        <>
          <div className="prod-filters" role="region" aria-label="Filtros da tabela de corretoras">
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

          {dados && !dados.tem_pel && dados.tem_pa ? (
            <div className="alert alert-warn" role="status" style={{ marginBottom: '14px' }}>
              {IconWarning}
              <span>Produção (Mapa/BI) não importada para esta data.</span>
            </div>
          ) : null}

          <div className="chart-legend" style={{ marginBottom: '10px' }}>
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

          <div className="table-wrap">
            {!dados || dados.itens.length === 0 ? (
              <ProducaoVazio
                titulo={
                  hasActiveFilters
                    ? 'Nenhuma corretora encontrada'
                    : 'Nenhuma corretora da sua carteira na produção'
                }
                descricao={
                  hasActiveFilters
                    ? 'Ajuste ou limpe os filtros para ver outras corretoras.'
                    : 'Ainda não há linhas de produção visíveis para a sua carteira nesta referência.'
                }
                acaoExtra={
                  hasActiveFilters
                    ? { label: 'Limpar filtros', onClick: clearFilters }
                    : undefined
                }
              />
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <caption className="sr-only">Produção por corretora</caption>
                  <thead>
                    <tr>
                      <th scope="col">#</th>
                      <th scope="col" aria-sort={ariaSort('nome')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('nome')}
                        >
                          Corretora{sortIcon('nome')}
                        </button>
                      </th>
                      <th scope="col">Mistura</th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('auto')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('auto')}
                        >
                          Auto{sortIcon('auto')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('residencial')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('residencial')}
                        >
                          Residencial{sortIcon('residencial')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('demais_re')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('demais_re')}
                        >
                          Demais RE{sortIcon('demais_re')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('total')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('total')}
                        >
                          Total PEL{sortIcon('total')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('itens')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('itens')}
                        >
                          Itens{sortIcon('itens')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('pct_obj')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('pct_obj')}
                        >
                          {usaPctGrupoBi ? '% do objetivo do grupo' : '% obj.'}
                          {sortIcon('pct_obj')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('premio_aceito')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('premio_aceito')}
                        >
                          {compHeader}
                          {sortIcon('premio_aceito')}
                        </button>
                      </th>
                      <th scope="col" className="num-col" aria-sort={ariaSort('premio_aceito_ano')}>
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => handleSort('premio_aceito_ano')}
                        >
                          Prêmio aceito no ano
                          {sortIcon('premio_aceito_ano')}
                        </button>
                      </th>
                      <th scope="col">Tendência</th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dados.itens.map((linha, idx) => {
                      const posAuto = Math.max(0, linha.auto ?? 0);
                      const posRes = Math.max(0, linha.residencial ?? 0);
                      const posDre = Math.max(0, linha.demais_re ?? 0);
                      const somaPos = posAuto + posRes + posDre || 1;
                      const pctValor = usaPctGrupoBi
                        ? linha.pct_obj_grupo_bi
                        : linha.pct_real_obj;
                      const fonteRealizado = linha.fontes.realizado ?? linha.fonte_pel;
                      const fonteItens = linha.fontes.itens;
                      const fontePct = usaPctGrupoBi
                        ? linha.fontes.pct_obj_grupo_bi
                        : linha.fontes.pct_real_obj;

                      return (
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
                          <td className="tabular">{idx + 1}</td>
                          <td className="corretor-col">
                            <div className="corretor-cell-meta">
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
                              {fonteRealizado === 'bi_xlsx' ? (
                                <span className="bi-tag" title="Complementado pelo BI">
                                  BI
                                </span>
                              ) : null}
                            </div>
                            {linha.documento_mascarado ? (
                              <div className="mono" style={{ fontSize: '11.5px', color: 'var(--text-muted)' }}>
                                {linha.documento_mascarado}
                              </div>
                            ) : null}
                          </td>
                          <td>
                            <span
                              className="mix-bar"
                              aria-label={`Mistura de produtos de ${linha.nome}`}
                            >
                              {posAuto > 0 ? (
                                <span
                                  className="mix-bar-seg"
                                  style={{
                                    width: `${(posAuto / somaPos) * 100}%`,
                                    background: 'var(--s-auto)',
                                  }}
                                />
                              ) : null}
                              {posRes > 0 ? (
                                <span
                                  className="mix-bar-seg"
                                  style={{
                                    width: `${(posRes / somaPos) * 100}%`,
                                    background: 'var(--s-res)',
                                  }}
                                />
                              ) : null}
                              {posDre > 0 ? (
                                <span
                                  className="mix-bar-seg"
                                  style={{
                                    width: `${(posDre / somaPos) * 100}%`,
                                    background: 'var(--s-dre)',
                                  }}
                                />
                              ) : null}
                            </span>
                          </td>
                          <td className={`num-col ${(linha.auto ?? 0) < 0 ? 'val-down' : ''}`}>
                            {formatarMoeda(linha.auto)}
                          </td>
                          <td
                            className={`num-col ${(linha.residencial ?? 0) < 0 ? 'val-down' : ''}`}
                          >
                            {formatarMoeda(linha.residencial)}
                          </td>
                          <td
                            className={`num-col ${(linha.demais_re ?? 0) < 0 ? 'val-down' : ''}`}
                          >
                            {formatarMoeda(linha.demais_re)}
                          </td>
                          <td className={`num-col ${(linha.total ?? 0) < 0 ? 'val-down' : ''}`}>
                            <strong>{formatarMoeda(linha.total)}</strong>
                          </td>
                          <td className="num-col">
                            {formatarInteiro(linha.itens)}
                            {linha.itens !== null && fonteItens === 'bi_xlsx' ? (
                              <>
                                {' '}
                                <span className="bi-tag" title="Itens complementados pelo BI">
                                  BI
                                </span>
                              </>
                            ) : null}
                          </td>
                          <td className="num-col">
                            {formatarPctPontos(pctValor)}
                            {pctValor !== null && fontePct === 'bi_xlsx' ? (
                              <>
                                {' '}
                                <span className="bi-tag" title="Percentual complementado pelo BI">
                                  BI
                                </span>
                              </>
                            ) : null}
                          </td>
                          <td className="num-col">{formatarMoeda(linha.premio_aceito)}</td>
                          <td
                            className={`num-col ${(linha.premio_aceito_ano ?? 0) < 0 ? 'val-down' : ''}`}
                          >
                            {formatarMoeda(linha.premio_aceito_ano)}
                          </td>
                          <td>
                            <Sparkline
                              values={linha.sparkline}
                              ariaLabel={`Tendência de prêmio aceito de ${linha.nome}`}
                            />
                          </td>
                          <td>{statusBadge(linha)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </AppShell>
  );
}
