import { useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import {
  consultarPortalParcelas,
  formatarSeguradora,
  formatPortalRateLimitError,
  parsePortalDecimal,
  PORTAL_BUSCA_MAX,
  PORTAL_BUSCA_MIN,
  PORTAL_PARCELAS_MAX_PAGINA,
  PORTAL_PARCELAS_POR_PAGINA,
  type PortalParcelasResponse,
} from '../../api/portal';
import { IconAlert, IconSearch } from '../../components/Icons';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import {
  formatarCompetencia,
  formatarInteiro,
  formatarMoeda2,
  PRODUTO_RAMO_INTERNO_LABEL,
} from '../../utils/producaoFormat';
import { usePortal } from './PortalContext';

function formatarProdutoParcela(produto: string | null): string {
  if (!produto) return '—';
  const chave = produto.trim().toLowerCase();
  if (chave in PRODUTO_RAMO_INTERNO_LABEL) {
    return PRODUTO_RAMO_INTERNO_LABEL[chave as keyof typeof PRODUTO_RAMO_INTERNO_LABEL];
  }
  return produto;
}

export function PortalParcelasPage() {
  useDocumentTitle('Parcelas · Portal do corretor');

  const {
    referenciasLoading,
    referenciasError,
    seguradora,
    seguradoraAtual,
    reloadReferencias,
    handlePortalError,
  } = usePortal();

  const [competenciaSelecionada, setCompetenciaSelecionada] = useState('');
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [buscaError, setBuscaError] = useState<string | null>(null);
  const [pagina, setPagina] = useState(1);
  const [dados, setDados] = useState<PortalParcelasResponse | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [reloadState, setReloadState] = useState({ count: 0, bypass: false });

  const compSelectId = useId();
  const buscaInputId = useId();
  const buscaErrorId = useId();

  const competencias = useMemo(() => {
    const lista = seguradoraAtual?.premio ?? [];
    return [...lista].sort((a, b) => b.competencia.localeCompare(a.competencia));
  }, [seguradoraAtual]);

  const competenciaAtiva = useMemo(() => {
    if (
      competenciaSelecionada &&
      competencias.some((item) => item.competencia === competenciaSelecionada)
    ) {
      return competenciaSelecionada;
    }
    return competencias[0]?.competencia ?? '';
  }, [competenciaSelecionada, competencias]);

  const temCompetencia = Boolean(seguradoraAtual && seguradora && competenciaAtiva);
  const requestKey = temCompetencia
    ? JSON.stringify({
        seguradora,
        competenciaAtiva,
        buscaAplicada,
        pagina,
        count: reloadState.count,
      })
    : null;
  const loading = referenciasLoading || (requestKey !== null && settledKey !== requestKey);

  useEffect(() => {
    if (referenciasLoading || !temCompetencia || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    consultarPortalParcelas(
      {
        seguradora,
        competencia: competenciaAtiva,
        busca: buscaAplicada || undefined,
        pagina,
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
        if (error instanceof ApiError) {
          if (error.status === 429) {
            setPageError(formatPortalRateLimitError(error));
            return;
          }
          if (error.status === 422) {
            const detail = error.detail ?? '';
            if (/competência|competencia|página|pagina/i.test(detail)) {
              setPageError(detail);
            } else {
              setPageError(
                `A busca deve ter entre ${PORTAL_BUSCA_MIN} e ${PORTAL_BUSCA_MAX} caracteres.`,
              );
            }
            return;
          }
        }
        setPageError('Não foi possível consultar suas parcelas agora.');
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
    temCompetencia,
    requestKey,
    seguradora,
    competenciaAtiva,
    buscaAplicada,
    pagina,
    reloadState.bypass,
    handlePortalError,
  ]);

  const handleBuscaSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const limpa = buscaInput.trim();
    if (limpa.length > 0 && (limpa.length < PORTAL_BUSCA_MIN || limpa.length > PORTAL_BUSCA_MAX)) {
      setBuscaError(
        `Digite entre ${PORTAL_BUSCA_MIN} e ${PORTAL_BUSCA_MAX} caracteres para buscar.`,
      );
      return;
    }
    setBuscaError(null);
    setBuscaAplicada(limpa);
    setPagina(1);
  };

  const porPagina = dados?.por_pagina || PORTAL_PARCELAS_POR_PAGINA;
  const totalPaginas = dados
    ? Math.min(PORTAL_PARCELAS_MAX_PAGINA, Math.max(1, Math.ceil(dados.total / porPagina)))
    : 1;

  return (
    <div className="portal-section">
      <header className="portal-page-head">
        <div>
          <h1 className="page-title">Parcelas</h1>
          <p className="page-desc">
            {seguradoraAtual
              ? `Prêmio aceito · ${formatarSeguradora(seguradoraAtual.codigo)}`
              : 'Consulte suas parcelas do prêmio aceito.'}
          </p>
        </div>
      </header>

      {temCompetencia ? (
        <form
          className="portal-filters"
          onSubmit={handleBuscaSubmit}
          role="search"
          aria-label="Filtrar parcelas"
          noValidate
        >
          <div className="portal-parcelas-controls">
            <div className="portal-filter-field">
              <label htmlFor={compSelectId} className="sr-only">
                Competência
              </label>
              <select
                id={compSelectId}
                aria-label="Competência"
                className="select portal-select"
                value={competenciaAtiva}
                onChange={(event) => {
                  setCompetenciaSelecionada(event.target.value);
                  setPagina(1);
                }}
              >
                {competencias.map((item) => (
                  <option key={item.competencia} value={item.competencia}>
                    {formatarCompetencia(item.competencia)}
                  </option>
                ))}
              </select>
            </div>

            <div className="portal-search-row">
              <div className="search-wrap portal-search-wrap">
                <span className="search-wrap-icon" aria-hidden="true">
                  {IconSearch}
                </span>
                <label htmlFor={buscaInputId} className="sr-only">
                  Buscar por segurado ou apólice
                </label>
                <input
                  id={buscaInputId}
                  type="search"
                  className="input"
                  placeholder="Segurado ou apólice (3–60 caract.)"
                  aria-label="Buscar por segurado ou apólice"
                  aria-invalid={buscaError ? 'true' : undefined}
                  aria-describedby={buscaError ? buscaErrorId : undefined}
                  maxLength={PORTAL_BUSCA_MAX}
                  value={buscaInput}
                  onChange={(event) => {
                    setBuscaInput(event.target.value);
                    if (buscaError) setBuscaError(null);
                  }}
                />
              </div>

              <button type="submit" className="btn btn-primary btn-sm">
                Buscar
              </button>
              {buscaAplicada ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setBuscaInput('');
                    setBuscaAplicada('');
                    setBuscaError(null);
                    setPagina(1);
                  }}
                >
                  Limpar
                </button>
              ) : null}
            </div>
          </div>

          {buscaError ? (
            <p id={buscaErrorId} className="field-error" role="alert">
              {IconAlert}
              <span>{buscaError}</span>
            </p>
          ) : null}
        </form>
      ) : null}

      {referenciasError ? (
        <ProducaoErro mensagem={referenciasError} onRetry={() => reloadReferencias(true)} />
      ) : pageError ? (
        <ProducaoErro
          mensagem={pageError}
          onRetry={() => setReloadState((prev) => ({ count: prev.count + 1, bypass: true }))}
        />
      ) : loading ? (
        <ProducaoSkeleton label="Consultando parcelas…" />
      ) : !temCompetencia ? (
        <ProducaoVazio
          titulo="Sua produção ainda não foi carregada"
          descricao="Nenhuma competência de prêmio aceito disponível no momento."
        />
      ) : !dados || dados.itens.length === 0 ? (
        <ProducaoVazio
          titulo="Nenhuma parcela encontrada"
          descricao={
            buscaAplicada
              ? 'Tente ajustar o termo de busca ou limpar o filtro.'
              : 'Não há parcelas registradas para esta competência.'
          }
        />
      ) : (
        <>
          <div className="portal-parcelas-meta">
            <span className="tabular">
              {formatarInteiro(dados.total)}{' '}
              {dados.total === 1 ? 'parcela' : 'parcelas'} em{' '}
              {formatarCompetencia(competenciaAtiva)}
            </span>
          </div>

          <ul className="portal-parcelas-list" aria-label="Lista de parcelas aceitas">
            {dados.itens.map((item, idx) => {
              const seguradoTexto =
                item.segurado && item.segurado.trim().length > 0 ? item.segurado : '—';
              return (
                <li
                  key={`${item.apolice ?? 'sem-apolice'}-${item.parcela ?? '0'}-${idx}`}
                  className="portal-parcela-card"
                >
                  <div className="portal-parcela-top">
                    <div className="portal-parcela-segurado">
                      <span className="portal-parcela-label">Segurado</span>
                      <span className="portal-parcela-nome">{seguradoTexto}</span>
                    </div>
                    <span className="portal-parcela-premio tabular">
                      {formatarMoeda2(parsePortalDecimal(item.premio))}
                    </span>
                  </div>

                  <div className="portal-parcela-details">
                    <div className="portal-parcela-chip">
                      <span className="portal-parcela-label">Apólice</span>
                      <span className="mono">{item.apolice ?? '—'}</span>
                    </div>
                    <div className="portal-parcela-chip">
                      <span className="portal-parcela-label">Parcela</span>
                      <span className="mono">{item.parcela ?? '—'}</span>
                    </div>
                    <div className="portal-parcela-chip">
                      <span className="portal-parcela-label">Produto</span>
                      <span className="badge badge-neutral">
                        {formatarProdutoParcela(item.produto)}
                      </span>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>

          {totalPaginas > 1 ? (
            <div className="pagination-bar portal-pagination" aria-label="Paginação de parcelas">
              <span className="tabular">
                Página {pagina} de {totalPaginas}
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
        </>
      )}
    </div>
  );
}
