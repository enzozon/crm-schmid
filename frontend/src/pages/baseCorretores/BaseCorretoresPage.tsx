import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent,
} from 'react';
import { MotionConfig } from 'motion/react';
import {
  SITUACOES_ORDEM,
  SITUACAO_META,
  SUSEP_ALERTA_TOOLTIP,
  exportarBaseCorretoresExcel,
  listBaseCorretores,
  listFilaRevisao,
  listSeguradorasBase,
  type CorretoraBase,
  type FiltroSituacao,
  type SeguradoraBase,
} from '../../api/baseCorretores';
import { ApiError } from '../../api/client';
import { isPapelInterno } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconDownload, IconPlus, IconSearch } from '../../components/Icons';
import { BaseCorretoresSubnav } from '../../components/baseCorretores/BaseCorretoresSubnav';
import {
  SeguradoraHeader,
  resolveMarcaSeguradora,
} from '../../components/baseCorretores/SeguradoraHeader';
import { SituacaoChip } from '../../components/baseCorretores/SituacaoChip';
import { Decisoes, type ItemDecisao } from '../../components/comum/Decisoes';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useInativacoesPendentes } from '../../hooks/useInativacoesPendentes';
import { Link, useRouter } from '../../router';
import { formatarCnpj } from '../../utils/documentos';
import './baseCorretores.css';

const POR_PAGINA = 50;

function formatarCidade(cidade: string | null, uf: string | null): string | null {
  const c = cidade?.trim();
  if (!c) {
    return null;
  }
  const u = uf?.trim();
  return u ? `${c}/${u}` : c;
}

function deveExibirFantasia(razaoSocial: string, nomeFantasia: string | null): boolean {
  const fantasia = nomeFantasia?.trim();
  if (!fantasia) {
    return false;
  }
  return fantasia.toLowerCase() !== razaoSocial.trim().toLowerCase();
}

export function BaseCorretoresPage() {
  useDocumentTitle('Base de Corretores');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canCreate = isPapelInterno(user?.papel);

  const [seguradoras, setSeguradoras] = useState<SeguradoraBase[]>([]);
  const [itens, setItens] = useState<CorretoraBase[]>([]);
  const [total, setTotal] = useState(0);
  const [contagemSituacao, setContagemSituacao] = useState<Record<string, number>>({});
  const [settledQueryKey, setSettledQueryKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [scrolledX, setScrolledX] = useState(false);
  const [filtroAberto, setFiltroAberto] = useState(false);
  const [naFila, setNaFila] = useState(0);
  const isGestor = user?.papel === 'gestor';
  const inativacoes = useInativacoesPendentes();

  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [seguradoraFiltro, setSeguradoraFiltro] = useState('');
  const [situacoesFiltro, setSituacoesFiltro] = useState<FiltroSituacao[]>([]);
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const searchInputId = useId();
  const seguradoraSelectId = useId();

  const queryKey = JSON.stringify({
    buscaAplicada,
    seguradoraFiltro,
    situacoesFiltro,
    pagina,
    reloadKey,
  });
  const loading = settledQueryKey !== queryKey;

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  // Debounce da busca enquanto o usuário digita
  useEffect(() => {
    const trimmed = buscaInput.trim();
    if (trimmed === buscaAplicada) {
      return;
    }
    const timer = window.setTimeout(() => {
      setBuscaAplicada(trimmed);
      setPagina(1);
    }, 250);
    return () => {
      window.clearTimeout(timer);
    };
  }, [buscaInput, buscaAplicada]);

  // Carrega catálogo de seguradoras na ordem oficial (em paralelo à lista)
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    listSeguradorasBase(controller.signal)
      .then((list) => {
        if (!active) return;
        setSeguradoras(list);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') {
          return;
        }
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [handleUnauthorized]);

  // Só o gestor decide: o aviso de pendências é dele. Falha não mostra aviso nenhum.
  useEffect(() => {
    if (!isGestor) return;
    let active = true;
    const controller = new AbortController();
    listFilaRevisao({ porPagina: 1 }, controller.signal)
      .then((res) => {
        if (active) setNaFila(res.abas ? res.total : 0);
      })
      .catch(() => {});
    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor]);

  // Carrega página da base de corretores conforme filtros
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    listBaseCorretores(
      {
        busca: buscaAplicada || undefined,
        seguradora: seguradoraFiltro || undefined,
        situacoes: situacoesFiltro.length > 0 ? situacoesFiltro : undefined,
        pagina,
        porPagina: POR_PAGINA,
      },
      controller.signal,
    )
      .then((response) => {
        if (!active) return;
        setItens(response.itens);
        setTotal(response.total);
        setContagemSituacao(response.contagem_situacao ?? {});
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') {
          return;
        }
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar a base de corretores.');
      })
      .finally(() => {
        if (!active) return;
        setSettledQueryKey(queryKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [
    buscaAplicada,
    seguradoraFiltro,
    situacoesFiltro,
    pagina,
    reloadKey,
    queryKey,
    handleUnauthorized,
  ]);

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBuscaAplicada(buscaInput.trim());
    setPagina(1);
  };

  const toggleSituacao = (sit: FiltroSituacao) => {
    setSituacoesFiltro((prev) =>
      prev.includes(sit) ? prev.filter((item) => item !== sit) : [...prev, sit],
    );
    setPagina(1);
  };

  const clearFilters = () => {
    setBuscaInput('');
    setBuscaAplicada('');
    setSeguradoraFiltro('');
    setSituacoesFiltro([]);
    setPagina(1);
  };

  const handleExportExcel = async () => {
    setExportError(null);
    setExporting(true);
    try {
      await exportarBaseCorretoresExcel({
        busca: buscaInput.trim() || buscaAplicada || undefined,
        seguradora: seguradoraFiltro || undefined,
        situacoes: situacoesFiltro.length > 0 ? situacoesFiltro : undefined,
      });
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setExportError('Não foi possível exportar o Excel agora. Tente novamente.');
    } finally {
      setExporting(false);
    }
  };

  const openCorretora = (corretoraId: string) => {
    navigate(`/corretores/${corretoraId}`, { state: { from: '/base-corretores' } });
  };

  const handleRowClick = (event: MouseEvent<HTMLTableRowElement>, corretoraId: string) => {
    const target = event.target as HTMLElement | null;
    if (target?.closest('a, button')) {
      return;
    }
    openCorretora(corretoraId);
  };

  const handleRowKeyDown = (event: KeyboardEvent<HTMLTableRowElement>, corretoraId: string) => {
    if (event.target !== event.currentTarget) {
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openCorretora(corretoraId);
    }
  };

  const seguradoraSelecionada = useMemo(
    () => seguradoras.find((seg) => seg.codigo === seguradoraFiltro) ?? null,
    [seguradoras, seguradoraFiltro],
  );

  const hasActiveFilters =
    buscaInput.trim().length > 0 ||
    buscaAplicada.length > 0 ||
    seguradoraFiltro.length > 0 ||
    situacoesFiltro.length > 0;

  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const inicioRegistro = total === 0 ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fimRegistro = Math.min(total, pagina * POR_PAGINA);

  const celulaDestacada = (situacao: string | null, segCodigo: string): boolean => {
    const matchSeg = !seguradoraFiltro || seguradoraFiltro === segCodigo;
    if (situacoesFiltro.length === 0) {
      return matchSeg;
    }
    const sitKey: FiltroSituacao = (situacao ?? 'vazio') as FiltroSituacao;
    return matchSeg && situacoesFiltro.includes(sitKey);
  };

  const pendencias: ItemDecisao[] = [];
  if (isGestor && naFila > 0) {
    pendencias.push({
      id: 'fila',
      titulo: `${naFila} ${naFila === 1 ? 'item' : 'itens'} na fila de revisão`,
      texto: 'Dados que as regras automáticas não resolveram sozinhas.',
      acoes: (
        <Link to="/base-corretores/revisao" className="btn btn-primary">
          Revisar a fila
        </Link>
      ),
    });
  }
  if (isGestor && inativacoes > 0) {
    pendencias.push({
      id: 'inativacoes',
      titulo: `${inativacoes} ${inativacoes === 1 ? 'pedido' : 'pedidos'} de inativação`,
      texto: 'A corretora só muda quando o gestor aprova.',
      acoes: (
        <Link to="/base-corretores/inativacoes" className="btn btn-secondary">
          Ver pedidos
        </Link>
      ),
    });
  }

  return (
    <AppShell sectionTitle="Base de Corretores" wide>
      <MotionConfig reducedMotion="user">
      <div className="base-nova">
      <div className="page-header base-page-header">
        <div>
          <h1 className="page-title">Base de Corretores</h1>
        </div>
        <div className="base-header-actions">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={exporting}
            aria-busy={exporting}
            onClick={handleExportExcel}
          >
            {IconDownload}
            <span>{exporting ? 'Exportando…' : 'Exportar Excel'}</span>
          </button>
          {canCreate ? (
            <Link to="/base-corretores/nova" className="btn btn-primary">
              {IconPlus}
              <span>Nova corretora</span>
            </Link>
          ) : null}
        </div>
      </div>

      <BaseCorretoresSubnav />

      {pendencias.length > 0 ? (
        <Decisoes
          rotulo="Esperando decisão"
          titulo="Esperando sua decisão"
          vazio=""
          itens={pendencias}
        />
      ) : null}

      {exportError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '14px' }}>
          {IconAlert}
          <span>{exportError}</span>
        </div>
      ) : null}

      <section className="base-filter-card" aria-label="Busca e filtros">
        <div className="base-filter-top">
          <form className="search-wrap base-search-wrap" onSubmit={handleSearchSubmit} role="search">
            <label htmlFor={searchInputId} className="sr-only">
              Buscar por nome, CNPJ ou SUSEP
            </label>
            <span className="search-wrap-icon">{IconSearch}</span>
            <input
              id={searchInputId}
              type="search"
              className="input"
              placeholder="Buscar por razão social, fantasia, CNPJ ou SUSEP…"
              value={buscaInput}
              onChange={(event) => setBuscaInput(event.target.value)}
            />
          </form>

          <label htmlFor={seguradoraSelectId} className="sr-only">
            Filtrar por seguradora
          </label>
          <select
            id={seguradoraSelectId}
            aria-label="Filtrar por seguradora"
            className="select base-filter-select"
            value={seguradoraFiltro}
            onChange={(event) => {
              setSeguradoraFiltro(event.target.value);
              setPagina(1);
            }}
          >
            <option value="">Todas as seguradoras</option>
            {seguradoras.map((seg) => (
              <option key={seg.codigo} value={seg.codigo}>
                {seg.nome}
              </option>
            ))}
          </select>

          {hasActiveFilters ? (
            <button
              type="button"
              className="btn btn-sm base-btn-clear"
              onClick={clearFilters}
            >
              Limpar filtros
            </button>
          ) : null}

          <div className="base-total-pill tabular" aria-live="polite">
            {loading ? (
              'Carregando…'
            ) : pageError ? (
              '—'
            ) : (
              <>
                <strong>{total}</strong> {total === 1 ? 'corretora' : 'corretoras'}
              </>
            )}
          </div>
        </div>

        <button
          type="button"
          className="btn btn-secondary base-filtro-botao"
          aria-expanded={filtroAberto}
          onClick={() => setFiltroAberto((v) => !v)}
        >
          Filtrar por situação
          {situacoesFiltro.length > 0 ? ` (${situacoesFiltro.length})` : ''}
        </button>

        <div
          data-aberto={filtroAberto || undefined}
          className={`base-situacoes-bar${situacoesFiltro.length > 0 ? ' ativo' : ''}`}
          role="group"
          aria-label="Filtrar por situação"
        >
          <span className="base-situacoes-rot">
            Situação{seguradoraSelecionada ? ` na ${seguradoraSelecionada.nome}` : ''}:
          </span>

          {SITUACOES_ORDEM.map((sit) => {
            const meta = SITUACAO_META[sit];
            const pressed = situacoesFiltro.includes(sit);
            const count = contagemSituacao[sit] ?? 0;
            return (
              <button
                key={sit}
                type="button"
                className={`base-fchip${meta.darkOutline ? ' base-chip-dark-outline' : ''}`}
                aria-pressed={pressed}
                style={{ backgroundColor: meta.bg, color: meta.fg }}
                onClick={() => toggleSituacao(sit)}
              >
                <span>{meta.label}</span>
                <span className="base-fchip-count">{pageError ? '—' : count}</span>
              </button>
            );
          })}

          <button
            type="button"
            className="base-fchip base-fchip-neutro"
            aria-pressed={situacoesFiltro.includes('vazio')}
            onClick={() => toggleSituacao('vazio')}
          >
            <span>Sem informação</span>
            <span className="base-fchip-count">{pageError ? '—' : (contagemSituacao.vazio ?? 0)}</span>
          </button>
        </div>
      </section>

      {pageError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '14px' }}>
          {IconAlert}
          <span style={{ flex: 1 }}>{pageError}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setPageError(null);
              setReloadKey((prev) => prev + 1);
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : null}

      {!pageError || loading ? (
        <div className="table-wrap base-table-card">
        {loading ? (
          <div className="empty-state" role="status" aria-live="polite">
            <p className="empty-desc">Carregando base de corretores…</p>
          </div>
        ) : itens.length === 0 ? (
          <div className="empty-state">
            <h2 className="empty-title">Nenhuma corretora encontrada</h2>
            <p className="empty-desc">
              {hasActiveFilters
                ? 'Ajuste a busca ou os filtros de seguradora e situação.'
                : 'Ainda não há corretoras carregadas na base.'}
            </p>
            {hasActiveFilters ? (
              <button type="button" className="btn btn-secondary" onClick={clearFilters}>
                Limpar filtros
              </button>
            ) : null}
          </div>
        ) : (
          <>
            <div
              className={`table-scroll base-table-scroll${scrolledX ? ' scrolled-x' : ''}`}
              onScroll={(event) => setScrolledX(event.currentTarget.scrollLeft > 2)}
            >
              <table className="data-table base-matrix-table">
                <caption className="sr-only">
                  Base de corretores com situação por seguradora
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className="base-sticky-col base-col-corretora">
                      Corretora
                    </th>
                    {seguradoras.map((seg) => (
                      <SeguradoraHeader
                        key={seg.codigo}
                        seguradora={seg}
                        marca={resolveMarcaSeguradora(seg)}
                        filtered={seguradoraFiltro === seg.codigo}
                      />
                    ))}
                    <th scope="col" className="base-col-cnpj">
                      CNPJ
                    </th>
                    <th scope="col" className="base-col-cidade">
                      Cidade
                    </th>
                    <th scope="col" className="base-col-susep">
                      SUSEP
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {itens.map((corretora) => {
                    const mostrarFantasia = deveExibirFantasia(
                      corretora.razao_social,
                      corretora.nome_fantasia,
                    );
                    const susepTooltip = corretora.susep_alerta
                      ? SUSEP_ALERTA_TOOLTIP[corretora.susep_alerta]
                      : null;
                    const cidadeFmt = formatarCidade(corretora.cidade, corretora.uf);
                    const doc = corretora.documento;
                    const docFmt = doc && /^\d{14}$/.test(doc) ? formatarCnpj(doc) : doc;
                    // Linha sob o nome (só CSS); as colunas completas ficam depois das seguradoras.
                    const resumo = [docFmt, cidadeFmt, corretora.susep && `SUSEP ${corretora.susep}`]
                      .filter(Boolean)
                      .join('\n');

                    return (
                      <tr
                        key={corretora.id}
                        className="base-matrix-row"
                        tabIndex={0}
                        aria-label={`Abrir ficha de ${corretora.razao_social}`}
                        onClick={(event) => handleRowClick(event, corretora.id)}
                        onKeyDown={(event) => handleRowKeyDown(event, corretora.id)}
                      >
                        <td className="base-sticky-col base-col-corretora" data-resumo={resumo || undefined}>
                          <div className="base-corr-main">
                            <Link
                              to={`/corretores/${corretora.id}`}
                              state={{ from: '/base-corretores' }}
                              className="base-corr-razao"
                            >
                              {corretora.razao_social}
                            </Link>
                            {susepTooltip ? (
                              <span
                                className="badge badge-error base-susep-badge"
                                title={susepTooltip}
                              >
                                Sem SUSEP
                              </span>
                            ) : null}
                          </div>
                          {mostrarFantasia ? (
                            <div className="base-corr-fantasia">{corretora.nome_fantasia}</div>
                          ) : null}
                        </td>
                        {seguradoras.map((seg) => {
                          const situacao = corretora.vinculos[seg.codigo]?.situacao ?? null;
                          const esmaecido = !celulaDestacada(situacao, seg.codigo);
                          return (
                            <td
                              key={seg.codigo}
                              data-rotulo={seg.nome}
                              className={`base-seg-td${esmaecido ? ' base-seg-td-esmaecido' : ''}`}
                            >
                              <SituacaoChip situacao={situacao} seguradoraNome={seg.nome} />
                            </td>
                          );
                        })}
                        <td className="base-col-cnpj mono">
                          {docFmt || <span className="base-empty-dash">—</span>}
                        </td>
                        <td className="base-col-cidade">
                          {cidadeFmt ?? <span className="base-empty-dash">—</span>}
                        </td>
                        <td className="base-col-susep mono">
                          {corretora.susep ? (
                            corretora.susep
                          ) : (
                            <span className="base-empty-dash">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="pagination-bar" aria-label="Paginação da base de corretores">
              <span className="tabular">
                Mostrando {inicioRegistro}–{fimRegistro} de {total}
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
          </>
        )}
        </div>
      ) : null}
      </div>
      </MotionConfig>
    </AppShell>
  );
}
