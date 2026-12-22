import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { listarTodosCorretores } from '../../components/producao/listarTodosCorretores';
import {
  getReferenciasProducao,
  listNaoVinculadosProducao,
  listVinculosProducao,
  reprocessarDocumentoProducao,
  salvarVinculoProducao,
  type NaoVinculadoItem,
  type ReferenciasProducao,
  type VinculoProducao,
} from '../../api/producao';
import type { CorretorResumo } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconUpload } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { NomeCorretora } from '../../components/producao/NomeCorretora';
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
  formatarCompetencia,
  formatarMoeda,
  formatarMoeda2,
  podeImportarProducao,
} from '../../utils/producaoFormat';

const CONFIRMAR_TRANSFERENCIA_PREFIX = 'confirmar_transferencia:';

interface ConfirmacaoTransferencia {
  chaveOrigem: string;
  nomeExibicao: string;
  corretorId: string;
  corretorNome: string;
  linhas: number;
}

function parseConfirmarTransferencia(detail: string | undefined): number | null {
  if (!detail?.startsWith(CONFIRMAR_TRANSFERENCIA_PREFIX)) return null;
  const raw = detail.slice(CONFIRMAR_TRANSFERENCIA_PREFIX.length).trim();
  if (!/^\d+$/.test(raw)) return null;
  const linhas = Number.parseInt(raw, 10);
  return Number.isSafeInteger(linhas) ? linhas : null;
}

function isItemPremioAceito(item: NaoVinculadoItem): boolean {
  return item.chave_origem.startsWith('pa:');
}

export function ProducaoNaoVinculadosPage() {
  useDocumentTitle('Produção · Bradesco · Não vinculados');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canManage = podeImportarProducao(user?.papel);
  const isGestor = user?.papel === 'gestor';

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [referenciaFiltro, setReferenciaFiltro] = useState('');
  const [competenciaFiltro, setCompetenciaFiltro] = useState('');
  const [buscaInput, setBuscaInput] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const [naoVinculados, setNaoVinculados] = useState<NaoVinculadoItem[]>([]);
  const [vinculos, setVinculos] = useState<VinculoProducao[]>([]);
  const [corretores, setCorretores] = useState<CorretorResumo[]>([]);

  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const [selecaoPendentes, setSelecaoPendentes] = useState<Record<string, string>>({});
  const [selecaoVinculos, setSelecaoVinculos] = useState<Record<string, string>>({});
  const [salvandoChave, setSalvandoChave] = useState<string | null>(null);
  const [confirmacaoTransferencia, setConfirmacaoTransferencia] =
    useState<ConfirmacaoTransferencia | null>(null);

  const [documentoInput, setDocumentoInput] = useState('');
  const [reprocessando, setReprocessando] = useState(false);

  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const refSelectId = useId();
  const compSelectId = useId();
  const buscaInputId = useId();
  const docInputId = useId();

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

  // Carrega dados de apoio (referências e corretores da Carteira)
  useEffect(() => {
    if (!canManage) return;

    let active = true;
    const controller = new AbortController();

    const safeLookup = <T,>(promise: Promise<T>): Promise<T | null> =>
      promise.catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return null;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
        return null;
      });

    void Promise.all([
      safeLookup(getReferenciasProducao(controller.signal)),
      safeLookup(listarTodosCorretores(controller.signal)),
    ]).then(([refsData, corretoresData]) => {
      if (!active) return;
      if (refsData) setReferencias(refsData);
      if (corretoresData) setCorretores(corretoresData);
    });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canManage, handleUnauthorized]);

  const requestKey = canManage
    ? JSON.stringify({ referenciaFiltro, competenciaFiltro, buscaAplicada, reloadKey })
    : null;
  const initialLoading = canManage && settledKey === null;

  useEffect(() => {
    if (!canManage || !requestKey) return;

    let active = true;
    const controller = new AbortController();

    Promise.all([
      listNaoVinculadosProducao(
        {
          referencia: referenciaFiltro || undefined,
          competencia_pa: competenciaFiltro || undefined,
          busca: buscaAplicada || undefined,
        },
        controller.signal,
      ),
      listVinculosProducao(controller.signal),
    ])
      .then(([pendentes, salvos]) => {
        if (!active) return;
        setNaoVinculados(pendentes);
        setVinculos(salvos);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar os não vinculados e de-paras.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canManage, requestKey, referenciaFiltro, competenciaFiltro, buscaAplicada, handleUnauthorized]);

  const referenciasDisponiveis = useMemo(() => {
    if (!referencias) return [];
    const datas = new Set<string>();
    for (const item of referencias.mapa) datas.add(item.referencia);
    for (const item of referencias.bi) datas.add(item.referencia);
    return Array.from(datas).sort((a, b) => b.localeCompare(a));
  }, [referencias]);

  const pendentesPel = useMemo(
    () => naoVinculados.filter((item) => !isItemPremioAceito(item)),
    [naoVinculados],
  );
  const pendentesPa = useMemo(
    () => naoVinculados.filter((item) => isItemPremioAceito(item)),
    [naoVinculados],
  );

  const executarVinculo = async (
    chaveOrigem: string,
    nomeExibicao: string,
    corretorId: string,
    confirmarLinhas: number | null,
  ) => {
    setSalvandoChave(chaveOrigem);
    setActionError(null);
    setActionSuccess(null);

    try {
      const res = await salvarVinculoProducao({
        chave_origem: chaveOrigem,
        corretor_id: corretorId,
        importacoes: [],
        confirmar_linhas: confirmarLinhas,
      });

      setConfirmacaoTransferencia(null);
      setActionSuccess(
        `Vínculo salvo para ${nomeExibicao} → ${res.vinculo.corretor_nome} em todas as referências ativas (${res.linhas_alteradas} linha(s) atualizada(s)).`,
      );
      setSelecaoPendentes((prev) => {
        const next = { ...prev };
        delete next[chaveOrigem];
        return next;
      });
      setSelecaoVinculos((prev) => {
        const next = { ...prev };
        delete next[chaveOrigem];
        return next;
      });
      setReloadKey((k) => k + 1);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        setConfirmacaoTransferencia(null);
        handleUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        const linhas = parseConfirmarTransferencia(error.detail);
        if (linhas !== null) {
          const corretorNome =
            corretores.find((corr) => corr.id === corretorId)?.nome ?? 'o corretor selecionado';
          setConfirmacaoTransferencia({
            chaveOrigem,
            nomeExibicao,
            corretorId,
            corretorNome,
            linhas,
          });
          return;
        }
      }
      setConfirmacaoTransferencia(null);
      setActionError(
        error instanceof ApiError && error.detail
          ? error.detail
          : 'Não foi possível salvar o vínculo.',
      );
    } finally {
      setSalvandoChave(null);
    }
  };

  const handleVincular = async (chaveOrigem: string, nomeExibicao: string, corretorId: string) => {
    if (!corretorId) {
      setActionError('Escolha um corretor da Carteira antes de vincular.');
      setActionSuccess(null);
      return;
    }

    await executarVinculo(chaveOrigem, nomeExibicao, corretorId, null);
  };

  const confirmandoTransferencia =
    confirmacaoTransferencia !== null && salvandoChave === confirmacaoTransferencia.chaveOrigem;

  const handleFecharConfirmacao = useCallback(() => {
    if (confirmandoTransferencia) return;
    setConfirmacaoTransferencia(null);
  }, [confirmandoTransferencia]);

  const handleConfirmarTransferencia = async () => {
    if (!confirmacaoTransferencia) return;
    await executarVinculo(
      confirmacaoTransferencia.chaveOrigem,
      confirmacaoTransferencia.nomeExibicao,
      confirmacaoTransferencia.corretorId,
      confirmacaoTransferencia.linhas,
    );
  };

  const handleReprocessar = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const digitos = documentoInput.replace(/\D/g, '');
    if (digitos.length !== 11 && digitos.length !== 14) {
      setActionError('Informe um CPF (11 dígitos) ou CNPJ (14 dígitos) válido para reprocessar.');
      setActionSuccess(null);
      return;
    }

    setReprocessando(true);
    setActionError(null);
    setActionSuccess(null);

    try {
      const res = await reprocessarDocumentoProducao(digitos);
      setActionSuccess(
        `Reprocessamento concluído: ${res.linhas_alteradas} linha(s) de Prêmio Aceito vinculada(s).`,
      );
      setDocumentoInput('');
      setReloadKey((k) => k + 1);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setActionError(
        error instanceof ApiError && error.detail
          ? error.detail
          : 'Não foi possível reprocessar o documento informado.',
      );
    } finally {
      setReprocessando(false);
    }
  };

  if (!canManage) {
    return (
      <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
        <ProducaoSubnav />
        <ProducaoAcessoRestrito />
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={referencias ? (referencias.atual?.referencia ?? null) : undefined} />

      <div className="page-header">
        <div>
          <h1 className="page-title">Não vinculados e de-paras</h1>
          <p className="page-desc">
            Vincule corretoras pendentes do Mapa/BI à Carteira, gerencie de-paras salvos e
            reprocesse documentos de Prêmio Aceito após o cadastro.
          </p>
        </div>

        <Link to="/producao/bradesco/importar" className="btn btn-primary btn-sm">
          {IconUpload}
          <span>Importar arquivos</span>
        </Link>
      </div>

      <div className="filter-toolbar">
        {referenciasDisponiveis.length > 0 ? (
          <div>
            <label htmlFor={refSelectId} className="sr-only">
              Filtrar por referência Mapa/BI
            </label>
            <select
              id={refSelectId}
              aria-label="Filtrar por referência Mapa/BI"
              className="select filter-select"
              value={referenciaFiltro}
              onChange={(e) => setReferenciaFiltro(e.target.value)}
            >
              <option value="">Última referência ativa</option>
              {referenciasDisponiveis.map((ref) => (
                <option key={ref} value={ref}>
                  Mapa/BI: {formatarData(ref)}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {(referencias?.premio.length ?? 0) > 0 ? (
          <div>
            <label htmlFor={compSelectId} className="sr-only">
              Filtrar por competência PA
            </label>
            <select
              id={compSelectId}
              aria-label="Filtrar por competência PA"
              className="select filter-select"
              value={competenciaFiltro}
              onChange={(e) => setCompetenciaFiltro(e.target.value)}
            >
              <option value="">Última competência PA ativa</option>
              {referencias?.premio.map((item) => (
                <option key={item.competencia} value={item.competencia}>
                  PA: {formatarCompetencia(item.competencia)}
                </option>
              ))}
            </select>
          </div>
        ) : null}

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

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {actionError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
          {IconAlert}
          <span>{actionError}</span>
        </div>
      ) : null}

      {actionSuccess ? (
        <div className="alert alert-success" role="status" style={{ marginBottom: '16px' }}>
          {IconCheck}
          <span>{actionSuccess}</span>
        </div>
      ) : null}

      {initialLoading ? (
        <ProducaoSkeleton label="Carregando corretoras não vinculadas…" />
      ) : (
        <div className="detail-sections">
          <section className="surface-card" aria-labelledby="pendentes-pel-heading">
            <div className="detail-card-head">
              <div>
                <h2 id="pendentes-pel-heading" className="surface-card-title">
                  Pendentes do Mapa / BI ({pendentesPel.length})
                </h2>
                <p className="surface-card-desc">
                  Corretoras presentes nos snapshots ativos sem vínculo com a Carteira. Ao
                  vincular, o nome é ligado em todas as referências ativas do Bradesco.
                </p>
              </div>
            </div>

            {pendentesPel.length === 0 ? (
              <ProducaoVazio
                titulo={
                  buscaAplicada
                    ? 'Nenhuma ocorrência encontrada para a busca'
                    : 'Nenhuma corretora pendente no Mapa/BI'
                }
                descricao={
                  buscaAplicada
                    ? 'Ajuste ou limpe o termo de busca para ver outras corretoras pendentes.'
                    : 'Todas as ocorrências de produção da referência selecionada estão vinculadas à Carteira.'
                }
                acaoExtra={
                  buscaAplicada
                    ? {
                        label: 'Limpar busca',
                        onClick: () => {
                          setBuscaInput('');
                          setBuscaAplicada('');
                        },
                      }
                    : undefined
                }
              />
            ) : (
              <div className="table-wrap">
                <div className="table-scroll">
                  <table role="table" className="data-table tabela-bloco-movel">
                    <caption className="sr-only">
                      Corretoras não vinculadas no Mapa e Planilha BI
                    </caption>
                    <thead role="rowgroup">
                      <tr role="row">
                        <th role="columnheader" scope="col">Corretora (origem)</th>
                        <th role="columnheader" scope="col">Chave normalizada</th>
                        <th role="columnheader" scope="col" className="num-col">
                          Realizado ano
                        </th>
                        <th role="columnheader" scope="col">Corretor na Carteira</th>
                        <th role="columnheader" scope="col">Ação</th>
                      </tr>
                    </thead>
                    <tbody role="rowgroup">
                      {pendentesPel.map((item) => {
                        const rowKey = `${item.chave_origem}-${item.linha_origem}`;
                        const corretorSelecionado = selecaoPendentes[item.chave_origem] ?? '';
                        const salvando = salvandoChave === item.chave_origem;
                        return (
                          <tr role="row" key={rowKey}>
                            <td role="cell" className="corretor-col" data-rotulo="Corretora (origem)">
                              <div>
                                <strong>
                                  <NomeCorretora
                                    nome={item.nome_origem}
                                    nomeBradesco={item.nome_bradesco}
                                  />
                                </strong>
                                <div className="chart-note">Linha {item.linha_origem}</div>
                              </div>
                            </td>
                            <td role="cell" data-rotulo="Chave normalizada">
                              <code>{item.chave_origem}</code>
                            </td>
                            <td role="cell" className="num-col" data-rotulo="Realizado ano">{formatarMoeda(item.realizado_ano)}</td>
                            <td role="cell" data-rotulo="Corretor na Carteira">
                              <select
                                aria-label={`Corretor para ${item.nome_origem}`}
                                className="select select-compact"
                                value={corretorSelecionado}
                                disabled={salvando}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setSelecaoPendentes((prev) => ({
                                    ...prev,
                                    [item.chave_origem]: val,
                                  }));
                                }}
                              >
                                <option value="">Selecione um corretor…</option>
                                {corretores.map((corr) => (
                                  <option key={corr.id} value={corr.id}>
                                    {corr.nome}
                                  </option>
                                ))}
                              </select>
                            </td>
                            <td role="cell" className="bloco-acoes">
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                disabled={!corretorSelecionado || salvando}
                                onClick={() =>
                                  void handleVincular(
                                    item.chave_origem,
                                    item.nome_origem,
                                    corretorSelecionado,
                                  )
                                }
                              >
                                {salvando ? 'Vinculando…' : 'Vincular'}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          <section className="surface-card" aria-labelledby="pendentes-pa-heading">
            <div className="detail-card-head">
              <div>
                <h2 id="pendentes-pa-heading" className="surface-card-title">
                  Pendentes do Prêmio Aceito ({pendentesPa.length})
                </h2>
                <p className="surface-card-desc">
                  Parcelas cujo CPF/CNPJ ainda não estava cadastrado na Carteira. Cadastre a
                  corretora na Carteira e reprocesse o documento para vincular sem reimportar.
                </p>
              </div>

              <Link to="/corretores" className="btn btn-secondary btn-sm">
                Abrir Carteira
              </Link>
            </div>

            {pendentesPa.length > 0 ? (
              <div className="table-wrap">
                <div className="table-scroll">
                  <table className="data-table" style={{ minWidth: 0 }}>
                    <caption className="sr-only">
                      Documentos não vinculados no Prêmio Aceito
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Documento</th>
                        <th scope="col" className="num-col">
                          Prêmio aceito
                        </th>
                        <th scope="col">Origem</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pendentesPa.map((item) => (
                        <tr key={item.chave_origem}>
                          <td className="tabular">{item.documento ?? 'Documento ausente'}</td>
                          <td className="num-col">{formatarMoeda2(item.premio_pa)}</td>
                          <td>Linha {item.linha_origem}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : (
              <p className="chart-note">
                Nenhum documento pendente no Prêmio Aceito para a competência selecionada.
              </p>
            )}

            <form
              className="filter-toolbar"
              style={{ marginBottom: 0, alignItems: 'flex-end' }}
              onSubmit={(e) => void handleReprocessar(e)}
            >
              <div className="field" style={{ flex: '1 1 240px', maxWidth: '340px' }}>
                <label htmlFor={docInputId} className="field-label">
                  Reprocessar Prêmio Aceito por CPF/CNPJ
                </label>
                <input
                  id={docInputId}
                  type="text"
                  inputMode="numeric"
                  className="input"
                  placeholder="Digite o CPF (11 dígitos) ou CNPJ (14 dígitos)"
                  value={documentoInput}
                  disabled={reprocessando}
                  onChange={(e) => setDocumentoInput(e.target.value)}
                />
              </div>
              <button
                type="submit"
                className="btn btn-secondary btn-sm"
                disabled={reprocessando || documentoInput.trim().length === 0}
              >
                {reprocessando ? 'Reprocessando…' : 'Reprocessar documento'}
              </button>
            </form>
          </section>

          <section className="surface-card" aria-labelledby="deparas-salvos-heading">
            <div>
              <h2 id="deparas-salvos-heading" className="surface-card-title">
                De-paras salvos ({vinculos.length})
              </h2>
              <p className="surface-card-desc">
                Vínculos de nome (32 caracteres) aplicados em todas as referências ativas do
                Bradesco e em importações futuras.
              </p>
            </div>

            {vinculos.length === 0 ? (
              <p className="chart-note">Nenhum de-para salvo ainda.</p>
            ) : (
              <div className="table-wrap">
                <div className="table-scroll">
                  <table role="table" className="data-table tabela-bloco-movel">
                    <caption className="sr-only">De-paras salvos de produção</caption>
                    <thead role="rowgroup">
                      <tr role="row">
                        <th role="columnheader" scope="col">Chave de origem</th>
                        <th role="columnheader" scope="col">Corretor atual</th>
                        <th role="columnheader" scope="col">Atualizado em</th>
                        <th role="columnheader" scope="col">Alterar vínculo</th>
                      </tr>
                    </thead>
                    <tbody role="rowgroup">
                      {vinculos.map((vinc) => {
                        const selecionado = selecaoVinculos[vinc.chave_origem] ?? vinc.corretor_id;
                        const salvando = salvandoChave === vinc.chave_origem;
                        const mudou = selecionado !== vinc.corretor_id;
                        return (
                          <tr role="row" key={vinc.chave_origem}>
                            <td role="cell" data-rotulo="Chave de origem">
                              <code>{vinc.chave_origem}</code>
                            </td>
                            <td role="cell" data-rotulo="Corretor atual">
                              <strong>{vinc.corretor_nome}</strong>
                            </td>
                            <td role="cell" className="tabular" data-rotulo="Atualizado em">{formatarDataHora(vinc.criado_em)}</td>
                            <td role="cell" className="bloco-acoes" data-rotulo="Alterar vínculo">
                              <div className="row-actions">
                                <select
                                  aria-label={`Alterar corretor do de-para ${vinc.chave_origem}`}
                                  className="select select-compact"
                                  value={selecionado}
                                  disabled={salvando}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    setSelecaoVinculos((prev) => ({
                                      ...prev,
                                      [vinc.chave_origem]: val,
                                    }));
                                  }}
                                >
                                  {corretores.map((corr) => (
                                    <option key={corr.id} value={corr.id}>
                                      {corr.nome}
                                    </option>
                                  ))}
                                </select>
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  disabled={!mudou || salvando || !selecionado}
                                  onClick={() =>
                                    void handleVincular(
                                      vinc.chave_origem,
                                      vinc.chave_origem,
                                      selecionado,
                                    )
                                  }
                                >
                                  {salvando ? 'Salvando…' : 'Atualizar'}
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      <ModalDialog
        open={confirmacaoTransferencia !== null}
        title={
          isGestor
            ? 'Confirmar transferência em todas as referências'
            : 'Confirmar transferência para corretor com portal'
        }
        description={
          confirmacaoTransferencia
            ? isGestor
              ? `${confirmacaoTransferencia.linhas} ${
                  confirmacaoTransferencia.linhas === 1 ? 'linha vai' : 'linhas vão'
                } para ${confirmacaoTransferencia.corretorNome} em todas as referências ativas (incluindo eventuais linhas já ligadas a outro corretor ou acesso ao portal do corretor).`
              : `${confirmacaoTransferencia.linhas} ${
                  confirmacaoTransferencia.linhas === 1 ? 'linha vai' : 'linhas vão'
                } para ${confirmacaoTransferencia.corretorNome}, que tem acesso ao portal do corretor (em todas as referências ativas).`
            : undefined
        }
        onClose={handleFecharConfirmacao}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={handleFecharConfirmacao}
              disabled={confirmandoTransferencia}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void handleConfirmarTransferencia()}
              disabled={confirmandoTransferencia}
              aria-busy={confirmandoTransferencia}
            >
              {confirmandoTransferencia ? 'Confirmando…' : 'Confirmar transferência'}
            </button>
          </>
        }
      >
        <div className="alert alert-warn" role="status">
          {IconAlert}
          <span>
            {isGestor
              ? 'O vínculo liga o nome em todas as referências ativas do Bradesco e futuras importações. Linhas já ligadas a outro corretor serão transferidas e, se o corretor tiver acesso ao portal, as parcelas publicadas ficam disponíveis lá (o nome do segurado aparece quando o termo vigente tem revisão jurídica e há até cinco usuários corretores ativos).'
              : 'O vínculo liga o nome em todas as referências ativas do Bradesco e futuras importações. As parcelas publicadas ficam disponíveis no portal. O nome do segurado aparece quando o termo vigente tem revisão jurídica e há até cinco usuários corretores ativos.'}
          </span>
        </div>
      </ModalDialog>
    </AppShell>
  );
}
