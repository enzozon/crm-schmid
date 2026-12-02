import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import {
  ESTADOS_VINCULO,
  ESTADO_VINCULO_LABEL,
  SUSEP_ALERTA_TOOLTIP,
  listBaseCorretores,
  listSeguradorasBase,
  type CorretoraBase,
  type EstadoVinculo,
  type SeguradoraBase,
} from '../../api/baseCorretores';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconSearch } from '../../components/Icons';
import { BaseCorretoresSubnav } from '../../components/baseCorretores/BaseCorretoresSubnav';
import {
  SeguradoraHeader,
  resolveMarcaSeguradora,
} from '../../components/baseCorretores/SeguradoraHeader';
import { VinculoCell, VinculoLegenda } from '../../components/baseCorretores/VinculoCell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';

const POR_PAGINA = 50;

function formatarCidade(cidade: string | null, uf: string | null): string {
  const c = cidade?.trim();
  if (!c) {
    return '—';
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

  const { clearSession } = useAuth();
  const { navigate } = useRouter();

  const [seguradoras, setSeguradoras] = useState<SeguradoraBase[]>([]);
  const [itens, setItens] = useState<CorretoraBase[]>([]);
  const [total, setTotal] = useState(0);
  const [settledQueryKey, setSettledQueryKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [seguradoraFiltro, setSeguradoraFiltro] = useState('');
  const [situacaoFiltro, setSituacaoFiltro] = useState<EstadoVinculo | ''>('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const searchInputId = useId();
  const seguradoraSelectId = useId();
  const situacaoSelectId = useId();

  const queryKey = JSON.stringify({
    buscaAplicada,
    seguradoraFiltro,
    situacaoFiltro,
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

  // Carrega página da base de corretores conforme filtros
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    listBaseCorretores(
      {
        busca: buscaAplicada || undefined,
        seguradora: seguradoraFiltro || undefined,
        situacao: situacaoFiltro || undefined,
        pagina,
        porPagina: POR_PAGINA,
      },
      controller.signal,
    )
      .then((response) => {
        if (!active) return;
        setItens(response.itens);
        setTotal(response.total);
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
    situacaoFiltro,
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

  const clearFilters = () => {
    setBuscaInput('');
    setBuscaAplicada('');
    setSeguradoraFiltro('');
    setSituacaoFiltro('');
    setPagina(1);
  };

  const hasActiveFilters =
    buscaAplicada.length > 0 || seguradoraFiltro.length > 0 || situacaoFiltro.length > 0;
  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const inicioRegistro = total === 0 ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fimRegistro = Math.min(total, pagina * POR_PAGINA);

  return (
    <AppShell sectionTitle="Base de Corretores" wide>
      <div className="page-header base-page-header">
        <div>
          <h1 className="page-title">Base de Corretores</h1>
        </div>
      </div>

      <BaseCorretoresSubnav />

      <div className="base-filter-bar">
        <form className="search-wrap base-search-wrap" onSubmit={handleSearchSubmit} role="search">
          <label htmlFor={searchInputId} className="sr-only">
            Buscar por nome ou CNPJ
          </label>
          <span className="search-wrap-icon">{IconSearch}</span>
          <input
            id={searchInputId}
            type="search"
            className="input"
            placeholder="Buscar nome ou CNPJ"
            value={buscaInput}
            onChange={(event) => setBuscaInput(event.target.value)}
          />
        </form>

        <div className="base-filter-selects">
          <label htmlFor={seguradoraSelectId} className="sr-only">
            Seguradora
          </label>
          <select
            id={seguradoraSelectId}
            aria-label="Seguradora"
            className="select base-filter-select"
            value={seguradoraFiltro}
            onChange={(event) => {
              setSeguradoraFiltro(event.target.value);
              setPagina(1);
            }}
          >
            <option value="">Seguradora: Todas</option>
            {seguradoras.map((seg) => (
              <option key={seg.codigo} value={seg.codigo}>
                {seg.nome}
              </option>
            ))}
          </select>

          <label htmlFor={situacaoSelectId} className="sr-only">
            Situação
          </label>
          <select
            id={situacaoSelectId}
            aria-label="Situação"
            className="select base-filter-select"
            value={situacaoFiltro}
            onChange={(event) => {
              setSituacaoFiltro(event.target.value as EstadoVinculo | '');
              setPagina(1);
            }}
          >
            <option value="">Situação: Todas</option>
            {ESTADOS_VINCULO.map((estado) => (
              <option key={estado} value={estado}>
                {ESTADO_VINCULO_LABEL[estado]}
              </option>
            ))}
          </select>

          {hasActiveFilters ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
              Limpar
            </button>
          ) : null}
        </div>

        <div className="base-total-counter tabular" aria-live="polite">
          {loading ? 'Carregando…' : `${total} ${total === 1 ? 'corretora' : 'corretoras'}`}
        </div>
      </div>

      {pageError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '14px' }}>
          {IconAlert}
          <span style={{ flex: 1 }}>{pageError}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadKey((prev) => prev + 1)}
          >
            Tentar novamente
          </button>
        </div>
      ) : null}

      <div className="table-wrap">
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
            <div className="table-scroll base-table-scroll">
              <table className="data-table base-matrix-table">
                <caption className="sr-only">
                  Base de corretores com situação de vínculo por seguradora
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className="base-sticky-col base-col-corretora">
                      Corretora
                    </th>
                    <th scope="col" className="base-col-cidade">
                      Cidade
                    </th>
                    {seguradoras.map((seg) => (
                      <SeguradoraHeader
                        key={seg.codigo}
                        seguradora={seg}
                        marca={resolveMarcaSeguradora(seg)}
                      />
                    ))}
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

                    return (
                      <tr key={corretora.id}>
                        <td className="base-sticky-col base-col-corretora">
                          <div className="base-corr-main">
                            <Link to={`/corretores/${corretora.id}`} className="base-corr-razao">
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
                        <td className="base-col-cidade">
                          {formatarCidade(corretora.cidade, corretora.uf)}
                        </td>
                        {seguradoras.map((seg) => (
                          <td key={seg.codigo} className="base-seg-td">
                            <VinculoCell
                              vinculo={corretora.vinculos[seg.codigo]}
                              seguradoraNome={seg.nome}
                            />
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="base-table-footer">
              <VinculoLegenda />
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
    </AppShell>
  );
}
