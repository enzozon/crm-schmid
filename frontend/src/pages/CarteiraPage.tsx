import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError, listCorretores, listResponsaveis } from '../api/client';
import {
  ETAPA_BADGE_CLASS,
  ETAPA_LABEL,
  ETAPAS_CORRETOR,
  podeGerirCarteira,
  type Corretor,
  type CorretorResumo,
  type EtapaCorretor,
  type ResponsavelOut,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { CorretorFormModal } from '../components/CorretorFormModal';
import { IconAlert, IconPlus, IconSearch, IconWarning } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';

const POR_PAGINA = 20;

type ContagemPorEtapa = Partial<Record<EtapaCorretor, number>>;

function contarEtapas(itens: CorretorResumo[]): ContagemPorEtapa {
  const mapa: ContagemPorEtapa = {};
  for (const etapa of ETAPAS_CORRETOR) {
    mapa[etapa] = 0;
  }
  for (const item of itens) {
    mapa[item.etapa] = (mapa[item.etapa] ?? 0) + 1;
  }
  return mapa;
}

export function CarteiraPage() {
  useDocumentTitle('Carteira');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canManage = podeGerirCarteira(user?.papel);

  const [itens, setItens] = useState<CorretorResumo[]>([]);
  const [total, setTotal] = useState(0);
  const [settledQueryKey, setSettledQueryKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState('');

  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [etapasSelecionadas, setEtapasSelecionadas] = useState<EtapaCorretor[]>([]);
  const [responsavelFiltro, setResponsavelFiltro] = useState('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [totalTodas, setTotalTodas] = useState<number | null>(null);
  const [contagemEtapas, setContagemEtapas] = useState<ContagemPorEtapa>({});

  const [responsaveis, setResponsaveis] = useState<ResponsavelOut[]>([]);
  const [createOpen, setCreateOpen] = useState(false);

  const searchInputId = useId();
  const responsavelFilterId = useId();

  const queryKey = JSON.stringify({
    buscaAplicada,
    etapasSelecionadas,
    responsavelFiltro: canManage ? responsavelFiltro : '',
    pagina,
    reloadKey,
  });
  const loading = settledQueryKey !== queryKey;

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  // Debounce da busca para evitar excesso de requisições enquanto o usuário digita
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

  // Carrega lista de responsáveis comerciais apenas para administrativo/gestor
  useEffect(() => {
    if (!canManage) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    listResponsaveis(controller.signal)
      .then((list) => {
        if (!active) return;
        setResponsaveis(list);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canManage, handleUnauthorized]);

  // Carrega corretores conforme filtros e paginação
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    listCorretores(
      {
        busca: buscaAplicada || undefined,
        etapas: etapasSelecionadas.length > 0 ? etapasSelecionadas : undefined,
        responsavelId: canManage && responsavelFiltro ? responsavelFiltro : undefined,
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
        if (etapasSelecionadas.length === 0) {
          setTotalTodas(response.total);
          setContagemEtapas(contarEtapas(response.itens));
        } else if (etapasSelecionadas.length === 1) {
          const unicaEtapa = etapasSelecionadas[0]!;
          setContagemEtapas((prev) => ({ ...prev, [unicaEtapa]: response.total }));
        }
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
        setPageError('Não foi possível carregar a carteira de corretores.');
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
    etapasSelecionadas,
    responsavelFiltro,
    pagina,
    canManage,
    reloadKey,
    queryKey,
    handleUnauthorized,
  ]);

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = buscaInput.trim();
    setBuscaAplicada(trimmed);
    setPagina(1);
  };

  const toggleEtapa = (etapa: EtapaCorretor) => {
    setEtapasSelecionadas((prev) =>
      prev.includes(etapa) ? prev.filter((item) => item !== etapa) : [...prev, etapa],
    );
    setPagina(1);
  };

  const clearEtapas = () => {
    setEtapasSelecionadas([]);
    setPagina(1);
  };

  const clearAllFilters = () => {
    setBuscaInput('');
    setBuscaAplicada('');
    setEtapasSelecionadas([]);
    setResponsavelFiltro('');
    setPagina(1);
  };

  const handleCreated = (corretor: Corretor) => {
    setCreateOpen(false);
    setStatusMessage(`Corretor ${corretor.nome} cadastrado com sucesso.`);
    setPagina(1);
    setReloadKey((prev) => prev + 1);
  };

  const hasActiveFilters =
    buscaAplicada.length > 0 || etapasSelecionadas.length > 0 || responsavelFiltro.length > 0;
  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const inicioRegistro = total === 0 ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fimRegistro = Math.min(total, pagina * POR_PAGINA);

  return (
    <AppShell sectionTitle="Carteira">
      <div className="page-header">
        <div>
          <h1 className="page-title">Carteira de corretores</h1>
          <p className="page-desc">
            {canManage
              ? 'Consulte e gerencie todos os corretores parceiros da assessoria.'
              : 'Acompanhe os corretores da sua carteira, etapas do pipeline e interações.'}
          </p>
        </div>

        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setCreateOpen(true)}
        >
          {IconPlus}
          <span>Novo corretor</span>
        </button>
      </div>

      <div className="sr-only" role="status" aria-live="polite">
        {statusMessage}
      </div>

      <div className="filter-toolbar">
        <form className="search-wrap" onSubmit={handleSearchSubmit} role="search">
          <label htmlFor={searchInputId} className="sr-only">
            Buscar corretor
          </label>
          <span className="search-wrap-icon">{IconSearch}</span>
          <input
            id={searchInputId}
            type="search"
            className="input"
            placeholder="Buscar por nome, CPF/CNPJ ou SUSEP"
            value={buscaInput}
            onChange={(event) => setBuscaInput(event.target.value)}
          />
        </form>

        {canManage ? (
          <div>
            <label htmlFor={responsavelFilterId} className="sr-only">
              Filtrar por responsável
            </label>
            <select
              id={responsavelFilterId}
              aria-label="Filtrar por responsável"
              className="select filter-select"
              value={responsavelFiltro}
              onChange={(event) => {
                setResponsavelFiltro(event.target.value);
                setPagina(1);
              }}
            >
              <option value="">Todos os responsáveis</option>
              {responsaveis.map((resp) => (
                <option key={resp.id} value={resp.id}>
                  {resp.nome}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {hasActiveFilters ? (
          <button type="button" className="btn btn-ghost btn-sm" onClick={clearAllFilters}>
            Limpar filtros
          </button>
        ) : null}
      </div>

      <div className="chip-bar" role="group" aria-label="Filtrar por etapa">
        <button
          type="button"
          className="chip"
          aria-pressed={etapasSelecionadas.length === 0}
          onClick={clearEtapas}
        >
          <span>Todas</span>
          {totalTodas !== null ? (
            <>
              {' '}
              <span className="chip-count">{totalTodas}</span>
            </>
          ) : null}
        </button>

        {ETAPAS_CORRETOR.map((etapa) => {
          const pressed = etapasSelecionadas.includes(etapa);
          const count = contagemEtapas[etapa];
          return (
            <button
              key={etapa}
              type="button"
              className="chip"
              aria-pressed={pressed}
              onClick={() => toggleEtapa(etapa)}
            >
              <span>{ETAPA_LABEL[etapa]}</span>
              {count !== undefined ? (
                <>
                  {' '}
                  <span className="chip-count">{count}</span>
                </>
              ) : null}
            </button>
          );
        })}
      </div>

      {pageError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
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
            <p className="empty-desc">Carregando carteira…</p>
          </div>
        ) : itens.length === 0 ? (
          <div className="empty-state">
            <h2 className="empty-title">Nenhum corretor na sua carteira</h2>
            <p className="empty-desc">
              {hasActiveFilters
                ? 'Nenhum corretor corresponde aos filtros aplicados.'
                : 'Cadastre o primeiro corretor para começar a acompanhar o pipeline.'}
            </p>
            <div className="row-actions">
              {hasActiveFilters ? (
                <button type="button" className="btn btn-secondary" onClick={clearAllFilters}>
                  Limpar filtros
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setCreateOpen(true)}
              >
                {IconPlus}
                <span>Novo corretor</span>
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="table-scroll">
              <table className="data-table">
                <caption className="sr-only">Corretores da carteira Schmid</caption>
                <thead>
                  <tr>
                    <th scope="col">Nome</th>
                    <th scope="col">Documento</th>
                    <th scope="col">SUSEP</th>
                    <th scope="col">Etapa</th>
                    <th scope="col">Responsável</th>
                  </tr>
                </thead>
                <tbody>
                  {itens.map((corretor) => (
                    <tr key={corretor.id}>
                      <td>
                        <div className="corretor-cell-meta">
                          <Link to={`/corretores/${corretor.id}`} className="corretor-link">
                            {corretor.nome}
                          </Link>
                          <span className="badge badge-neutral">
                            {corretor.tipo.toUpperCase()}
                          </span>
                        </div>
                      </td>
                      <td className="mono">{corretor.documento ?? '—'}</td>
                      <td className="mono">{corretor.susep ?? '—'}</td>
                      <td>
                        <span className={ETAPA_BADGE_CLASS[corretor.etapa]}>
                          <span className="badge-dot" aria-hidden="true" />
                          <span>{ETAPA_LABEL[corretor.etapa]}</span>
                        </span>
                      </td>
                      <td>
                        <div className="responsavel-cell">
                          <span>{corretor.responsavel.nome}</span>
                          {!corretor.responsavel.valido ? (
                            <span
                              className="badge badge-warn"
                              title="Responsável inativo ou sem papel comercial — redistribuir"
                            >
                              {IconWarning}
                              <span>Responsável inválido</span>
                            </span>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="pagination-bar" aria-label="Paginação da carteira">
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

      <CorretorFormModal
        open={createOpen}
        mode="create"
        canChooseResponsavel={canManage}
        responsaveis={responsaveis}
        onClose={() => setCreateOpen(false)}
        onSuccess={handleCreated}
        onUnauthorized={handleUnauthorized}
      />
    </AppShell>
  );
}
