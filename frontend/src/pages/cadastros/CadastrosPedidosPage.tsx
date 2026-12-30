import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconSearch } from '../../components/Icons';
import {
  CadastrosSubnav,
  DuplicadoBadge,
  STATUS_LABEL,
  STATUS_ORDEM,
  StatusBadge,
} from '../../components/cadastros/status';
import '../../components/cadastros/cadastros.css';
import './proposta.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarCnpj, formatarDataHora } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import {
  POR_PAGINA,
  listarConfig,
  listarPares,
  type ItemPar,
  type StatusPar,
} from './api';

function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function CadastrosPedidosPage() {
  useDocumentTitle('Pedidos de cadastro');
  const { clearSession } = useAuth();
  const { navigate } = useRouter();

  const [buscaInput, setBuscaInput] = useState('');
  const [busca, setBusca] = useState('');
  const [status, setStatus] = useState<StatusPar | ''>('');
  const [seguradora, setSeguradora] = useState('');
  const [desde, setDesde] = useState('');
  const [ate, setAte] = useState('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [seguradoras, setSeguradoras] = useState<string[]>([]);
  const [itens, setItens] = useState<ItemPar[]>([]);
  const [total, setTotal] = useState(0);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  const buscaId = useId();
  const statusId = useId();
  const seguradoraId = useId();
  const desdeId = useId();
  const ateId = useId();

  const queryKey = JSON.stringify({ busca, status, seguradora, desde, ate, pagina, reloadKey });
  const loading = settledKey !== queryKey;

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const trimmed = buscaInput.trim();
    if (trimmed === busca) return;
    const timer = window.setTimeout(() => {
      setBusca(trimmed);
      setPagina(1);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [buscaInput, busca]);

  useEffect(() => {
    const controller = new AbortController();
    listarConfig(controller.signal)
      .then((lista) => setSeguradoras(lista.map((c) => c.seguradora)))
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) handleUnauthorized();
      });
    return () => controller.abort();
  }, [handleUnauthorized]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarPares(
      {
        q: busca || undefined,
        status: status || undefined,
        seguradora: seguradora || undefined,
        desde: desde || undefined,
        ate: ate || undefined,
        pagina,
      },
      controller.signal,
    )
      .then((resp) => {
        if (!active) return;
        setItens(resp.itens);
        setTotal(resp.total);
        setErro(null);
      })
      .catch((error: unknown) => {
        if (!active || abortado(error)) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setErro(
          error instanceof ApiError && error.status === 422
            ? 'Algum filtro está inválido. Confira o período.'
            : 'Não foi possível carregar os pedidos.',
        );
      })
      .finally(() => {
        if (active) setSettledKey(queryKey);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [busca, status, seguradora, desde, ate, pagina, queryKey, handleUnauthorized]);

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusca(buscaInput.trim());
    setPagina(1);
  };

  const temFiltro = Boolean(buscaInput.trim() || busca || status || seguradora || desde || ate);
  const limpar = () => {
    setBuscaInput('');
    setBusca('');
    setStatus('');
    setSeguradora('');
    setDesde('');
    setAte('');
    setPagina(1);
  };

  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const inicio = total === 0 ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fim = Math.min(total, pagina * POR_PAGINA);

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <div className="cad-proposta cad-pedidos">
        <div className="page-header">
          <div>
            <h1 className="page-title">Pedidos recebidos</h1>
            <p className="page-desc">
              Abra o pedido da corretora para conferir os dados e dar andamento ao cadastro.
            </p>
          </div>
        </div>

        <CadastrosSubnav />

        <section className="cad-filtros cad-pedidos-filtros" aria-label="Busca e filtros">
          <form className="cad-filtro cad-busca" onSubmit={onSubmit} role="search">
            <label htmlFor={buscaId} className="cad-filtro-label">
              Buscar por CNPJ, razão social ou protocolo
            </label>
            <div className="search-wrap">
              <span className="search-wrap-icon">{IconSearch}</span>
              <input
                id={buscaId}
                type="search"
                className="input"
                placeholder="CNPJ, corretora ou protocolo…"
                value={buscaInput}
                onChange={(e) => setBuscaInput(e.target.value)}
              />
            </div>
          </form>

          <div className="cad-filtro">
            <label htmlFor={statusId} className="cad-filtro-label">
              Status
            </label>
            <select
              id={statusId}
              className="select filter-select"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value as StatusPar | '');
                setPagina(1);
              }}
            >
              <option value="">Todos</option>
              {STATUS_ORDEM.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </div>

          <div className="cad-filtro">
            <label htmlFor={seguradoraId} className="cad-filtro-label">
              Seguradora
            </label>
            <select
              id={seguradoraId}
              className="select filter-select"
              value={seguradora}
              onChange={(e) => {
                setSeguradora(e.target.value);
                setPagina(1);
              }}
            >
              <option value="">Todas</option>
              {seguradoras.map((s) => (
                <option key={s} value={s}>
                  {obterMarcaSeguradora(s).nome}
                </option>
              ))}
            </select>
          </div>

          <div className="cad-filtro">
            <label htmlFor={desdeId} className="cad-filtro-label">
              Atualizado de
            </label>
            <input
              id={desdeId}
              type="date"
              className="input cad-data"
              value={desde}
              max={ate || undefined}
              onChange={(e) => {
                setDesde(e.target.value);
                setPagina(1);
              }}
            />
          </div>

          <div className="cad-filtro">
            <label htmlFor={ateId} className="cad-filtro-label">
              Atualizado até
            </label>
            <input
              id={ateId}
              type="date"
              className="input cad-data"
              value={ate}
              min={desde || undefined}
              onChange={(e) => {
                setAte(e.target.value);
                setPagina(1);
              }}
            />
          </div>

          {temFiltro ? (
            <button type="button" className="btn btn-ghost btn-sm cad-limpar" onClick={limpar}>
              Limpar filtros
            </button>
          ) : null}
        </section>

        {erro ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span style={{ flex: 1 }}>{erro}</span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setReloadKey((k) => k + 1)}
              disabled={loading}
              aria-busy={loading}
            >
              {loading ? 'Tentando…' : 'Tentar novamente'}
            </button>
          </div>
        ) : null}

        {(!erro || loading) && (
        <div className="table-wrap cad-pedidos-lista">
          {!loading && !erro && itens.length > 0 && (
            <h2 className="cad-secao-titulo">{total} {total === 1 ? 'cadastro encontrado' : 'cadastros encontrados'}</h2>
          )}
          {loading ? (
            <div className="empty-state" role="status" aria-live="polite">
              <p className="empty-desc">Carregando pedidos…</p>
            </div>
          ) : itens.length === 0 ? (
            <div className="empty-state">
              <h2 className="empty-title">Nenhum pedido encontrado</h2>
              <p className="empty-desc">
                {temFiltro
                  ? 'Ajuste a busca ou os filtros.'
                  : 'Os pedidos enviados pelo portal aparecem aqui.'}
              </p>
              {temFiltro ? (
                <button type="button" className="btn btn-secondary" onClick={limpar}>
                  Limpar filtros
                </button>
              ) : null}
            </div>
          ) : (
            <>
              <div className="table-scroll">
                <table className="data-table cad-tabela">
                  <caption className="sr-only">Pedidos de cadastro por seguradora</caption>
                  <thead>
                    <tr>
                      <th scope="col">Corretora</th>
                      <th scope="col">Seguradora</th>
                      <th scope="col">Status</th>
                      <th scope="col">Protocolo</th>
                      <th scope="col">Atualizado</th>
                      <th scope="col">Corretor avisado</th>
                    </tr>
                  </thead>
                  <tbody>
                    {itens.map((item) => (
                      <tr key={item.par_id} className={item.duplicado ? 'cad-pedido-duplicado' : undefined}>
                        <td>
                          <div className="cad-corretora">
                            <Link
                              to={`/cadastros/pedidos/${item.pedido_id}`}
                              className="corretor-link"
                            >
                              {item.razao_social}
                            </Link>
                            {item.duplicado ? <DuplicadoBadge /> : null}
                          </div>
                          <div className="cad-sub mono">{formatarCnpj(item.cnpj)}</div>
                        </td>
                        <td data-campo="Seguradora">{obterMarcaSeguradora(item.seguradora).nome}</td>
                        <td data-campo="Status">
                          <StatusBadge status={item.status} />
                        </td>
                        <td className="mono" data-campo="Protocolo">{item.protocolo}</td>
                        <td className="tabular" data-campo="Atualizado">{formatarDataHora(item.atualizado_em)}</td>
                        <td className="tabular" data-campo="Corretor avisado">
                          {item.corretor_avisado_em ? (
                            formatarDataHora(item.corretor_avisado_em)
                          ) : (
                            <span className="cad-vazio">Ainda não</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="pagination-bar" aria-label="Paginação dos pedidos">
                <span className="tabular" aria-live="polite">
                  {inicio}–{fim} de {total}
                </span>
                <div className="pagination-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={pagina <= 1}
                    onClick={() => setPagina((p) => Math.max(1, p - 1))}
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
                    onClick={() => setPagina((p) => Math.min(totalPaginas, p + 1))}
                  >
                    Próxima
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
        )}
      </div>
    </AppShell>
  );
}
