import { useCallback, useEffect, useId, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  HISTORICO_POR_PAGINA,
  listImportacoesProducao,
  type FonteProducao,
  type ImportacaoItem,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconUpload } from '../../components/Icons';
import {
  ProducaoAcessoRestrito,
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  FONTE_CURTA,
  formatarCompetencia,
  formatarInteiro,
  formatarMoeda2,
  podeImportarProducao,
  SITUACAO_IMPORTACAO_BADGE,
  SITUACAO_IMPORTACAO_LABEL,
} from '../../utils/producaoFormat';

function formatarConteudoResumo(item: ImportacaoItem): string {
  const partes: string[] = [];
  if (item.resumo.corretoras != null) {
    partes.push(`${formatarInteiro(item.resumo.corretoras)} corretoras`);
  }
  if (item.resumo.linhas != null) {
    partes.push(`${formatarInteiro(item.resumo.linhas)} linhas`);
  }
  if (item.resumo.parcelas != null && item.resumo.parcelas > 0) {
    partes.push(`${formatarInteiro(item.resumo.parcelas)} parcelas`);
  }
  if (item.resumo.soma != null) {
    partes.push(formatarMoeda2(item.resumo.soma));
  }
  return partes.length > 0 ? partes.join(' · ') : '—';
}

export function ProducaoHistoricoPage() {
  useDocumentTitle('Produção · Bradesco · Histórico');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canImport = podeImportarProducao(user?.papel);

  const [fonteFiltro, setFonteFiltro] = useState<FonteProducao | ''>('');
  const [pagina, setPagina] = useState(1);
  const [porPagina, setPorPagina] = useState(HISTORICO_POR_PAGINA);
  const [reloadKey, setReloadKey] = useState(0);

  const [itens, setItens] = useState<ImportacaoItem[]>([]);
  const [total, setTotal] = useState(0);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const fonteSelectId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const requestKey = canImport
    ? JSON.stringify({ fonteFiltro, pagina, reloadKey })
    : null;
  const loading = canImport && settledKey !== requestKey;

  useEffect(() => {
    if (!canImport || !requestKey) return;

    let active = true;
    const controller = new AbortController();

    listImportacoesProducao(
      {
        fonte: fonteFiltro || undefined,
        pagina,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return;
        setItens(res.itens);
        setTotal(res.total);
        setPorPagina(Math.max(1, res.por_pagina));
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar o histórico de importações.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canImport, requestKey, fonteFiltro, pagina, handleUnauthorized]);

  if (!canImport) {
    return (
      <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
        <ProducaoSubnav />
        <ProducaoAcessoRestrito />
      </AppShell>
    );
  }

  const totalPaginas = Math.max(1, Math.ceil(total / porPagina));

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav />

      <div className="page-header">
        <div>
          <h1 className="page-title">Histórico de importações</h1>
          <p className="page-desc">
            Acompanhe snapshots ativos, substituídos, prévias e motivos de publicação forçada.
          </p>
        </div>

        <Link to="/producao/bradesco/importar" className="btn btn-primary btn-sm">
          {IconUpload}
          <span>Importar arquivos</span>
        </Link>
      </div>

      <div className="filter-toolbar">
        <div>
          <label htmlFor={fonteSelectId} className="sr-only">
            Filtrar por fonte
          </label>
          <select
            id={fonteSelectId}
            aria-label="Filtrar por fonte"
            className="select filter-select"
            value={fonteFiltro}
            onChange={(e) => {
              setFonteFiltro(e.target.value as FonteProducao | '');
              setPagina(1);
            }}
          >
            <option value="">Todas as fontes</option>
            <option value="mapa_pdf">Mapa de Produção (PDF)</option>
            <option value="bi_xlsx">Planilha BI (.xlsx)</option>
            <option value="premio_aceito_xls">Prêmio Aceito (.xls)</option>
            <option value="api_bradesco">API Bradesco</option>
          </select>
        </div>
      </div>

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {loading ? (
        <ProducaoSkeleton label="Carregando histórico de importações…" />
      ) : itens.length === 0 ? (
        <ProducaoVazio
          titulo="Nenhuma importação encontrada"
          descricao={
            fonteFiltro
              ? 'Não há importações registradas para a fonte selecionada.'
              : 'Importe o primeiro arquivo de produção para inaugurar o histórico.'
          }
          mostrarCtaImportar={!fonteFiltro}
          acaoExtra={
            fonteFiltro
              ? {
                  label: 'Mostrar todas as fontes',
                  onClick: () => {
                    setFonteFiltro('');
                    setPagina(1);
                  },
                }
              : undefined
          }
        />
      ) : (
        <div className="table-wrap">
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">Histórico de importações da produção</caption>
              <thead>
                <tr>
                  <th scope="col">Quando</th>
                  <th scope="col">Quem</th>
                  <th scope="col">Fonte</th>
                  <th scope="col">Referência</th>
                  <th scope="col">Arquivo</th>
                  <th scope="col">Conteúdo</th>
                  <th scope="col">Situação</th>
                  <th scope="col">Motivo de forçar</th>
                </tr>
              </thead>
              <tbody>
                {itens.map((item) => (
                  <tr key={item.id}>
                    <td className="tabular">{formatarDataHora(item.importado_em)}</td>
                    <td>
                      {item.resumo.automatico
                        ? 'Coleta automática'
                        : (item.importado_por_nome ?? 'CLI / Sistema')}
                    </td>
                    <td>{FONTE_CURTA[item.fonte]}</td>
                    <td className="tabular">
                      {item.referencia
                        ? item.fonte === 'premio_aceito_xls'
                          ? formatarCompetencia(item.referencia)
                          : formatarData(item.referencia)
                        : '—'}
                    </td>
                    <td>{item.arquivo_nome ?? '—'}</td>
                    <td>{formatarConteudoResumo(item)}</td>
                    <td>
                      <span className={SITUACAO_IMPORTACAO_BADGE[item.situacao]}>
                        {SITUACAO_IMPORTACAO_LABEL[item.situacao]}
                      </span>
                    </td>
                    <td>{item.forcar_motivo ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPaginas > 1 ? (
            <div className="pagination-bar" aria-label="Paginação do histórico">
              <span className="tabular">Total: {formatarInteiro(total)} registros</span>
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
    </AppShell>
  );
}
