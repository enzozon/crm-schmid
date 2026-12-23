import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import {
  getReferenciasProducao,
  listRamosInternos,
  salvarRamosInternos,
  type ProdutoRamoInterno,
  type RamoInternoItem,
  type ReferenciasProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconPlus } from '../../components/Icons';
import {
  ProducaoAcessoRestrito,
  ProducaoErro,
  ProducaoSkeleton,
} from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import {
  podeGerenciarRamosInternos,
  PRODUTO_RAMO_INTERNO_LABEL,
  PRODUTOS_RAMO_INTERNO_OPCOES,
} from '../../utils/producaoFormat';

const MAX_CODIGO_RAMO = 999_999_999;

function ordenarPorCodigo(itens: RamoInternoItem[]): RamoInternoItem[] {
  return [...itens].sort((a, b) => a.codigo - b.codigo);
}

function indexarOriginais(itens: RamoInternoItem[]): Record<number, ProdutoRamoInterno> {
  const mapa: Record<number, ProdutoRamoInterno> = {};
  for (const item of itens) {
    mapa[item.codigo] = item.produto;
  }
  return mapa;
}

export function ProducaoRamosInternosPage() {
  useDocumentTitle('Produção · Bradesco · Ramos internos');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canManage = podeGerenciarRamosInternos(user?.papel);

  const [referencias, setReferencias] = useState<ReferenciasProducao | null>(null);
  const [itens, setItens] = useState<RamoInternoItem[]>([]);
  const [originais, setOriginais] = useState<Record<number, ProdutoRamoInterno>>({});
  const [reloadKey, setReloadKey] = useState(0);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const [novoCodigo, setNovoCodigo] = useState('');
  const [novoProduto, setNovoProduto] = useState<ProdutoRamoInterno>('residencial');
  const [formError, setFormError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const codigoInputId = useId();
  const produtoSelectId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const requestKey = canManage ? String(reloadKey) : null;
  const loading = canManage && settledKey !== requestKey;

  useEffect(() => {
    if (!canManage || !requestKey) return;

    let active = true;
    const controller = new AbortController();

    const refsPromise = getReferenciasProducao(controller.signal).catch((error: unknown) => {
      if (error instanceof DOMException && error.name === 'AbortError') return null;
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
      }
      return null;
    });

    Promise.all([listRamosInternos(controller.signal), refsPromise])
      .then(([ramosData, refsData]) => {
        if (!active) return;
        const ordenados = ordenarPorCodigo(ramosData);
        setItens(ordenados);
        setOriginais(indexarOriginais(ordenados));
        if (refsData) setReferencias(refsData);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setPageError('Não foi possível carregar o de-para de ramos internos.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canManage, requestKey, handleUnauthorized]);

  const temAlteracoes = useMemo(() => {
    const origCount = Object.keys(originais).length;
    if (itens.length !== origCount) return true;
    return itens.some((item) => originais[item.codigo] !== item.produto);
  }, [itens, originais]);

  const handleAdicionar = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const limpo = novoCodigo.trim();
    if (!/^\d+$/.test(limpo)) {
      setFormError('Informe um código numérico inteiro para o Ramo Interno.');
      setSaveSuccess(null);
      return;
    }

    const codigo = Number.parseInt(limpo, 10);
    if (!Number.isSafeInteger(codigo) || codigo < 0 || codigo > MAX_CODIGO_RAMO) {
      setFormError(`O código do ramo deve estar entre 0 e ${MAX_CODIGO_RAMO}.`);
      setSaveSuccess(null);
      return;
    }

    if (itens.some((item) => item.codigo === codigo)) {
      setFormError(`O código ${codigo} já está na lista.`);
      setSaveSuccess(null);
      return;
    }

    setItens((prev) => ordenarPorCodigo([...prev, { codigo, produto: novoProduto }]));
    setNovoCodigo('');
    setFormError(null);
    setSaveSuccess(null);
  };

  const handleAlterarProduto = (codigo: number, produto: ProdutoRamoInterno) => {
    setItens((prev) =>
      prev.map((item) => (item.codigo === codigo ? { ...item, produto } : item)),
    );
    setFormError(null);
    setSaveSuccess(null);
  };

  const handleRemoverRascunho = (codigo: number) => {
    if (codigo in originais) return;
    setItens((prev) => prev.filter((item) => item.codigo !== codigo));
    setFormError(null);
    setSaveSuccess(null);
  };

  const handleSalvar = async () => {
    if (!temAlteracoes || saving) return;

    setSaving(true);
    setFormError(null);
    setSaveSuccess(null);

    try {
      const salvos = await salvarRamosInternos(itens);
      const ordenados = ordenarPorCodigo(salvos);
      setItens(ordenados);
      setOriginais(indexarOriginais(ordenados));
      setSaveSuccess('De-para de ramos internos salvo com sucesso.');
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setFormError(
        error instanceof ApiError && error.detail
          ? error.detail
          : 'Não foi possível salvar o de-para de ramos internos.',
      );
    } finally {
      setSaving(false);
    }
  };

  if (!canManage) {
    return (
      <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
        <ProducaoSubnav />
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav
        atualizadoAte={referencias ? (referencias.atual?.referencia ?? null) : undefined}
      />

      <div className="page-header">
        <div>
          <h1 className="page-title">Ramos internos</h1>
          <p className="page-desc">
            Configure o de-para de códigos de Ramo Interno (Bradesco) usados para classificar o
            Prêmio Aceito em Auto, Residencial ou Demais RE. Códigos sem de-para permanecem como RE
            sem classificação.
          </p>
        </div>

        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={!temAlteracoes || saving || loading}
          onClick={() => void handleSalvar()}
        >
          {saving ? 'Salvando…' : 'Salvar alterações'}
        </button>
      </div>

      {pageError ? (
        <ProducaoErro mensagem={pageError} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : null}

      {formError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
          {IconAlert}
          <span>{formError}</span>
        </div>
      ) : null}

      {saveSuccess ? (
        <div className="alert alert-success" role="status" style={{ marginBottom: '16px' }}>
          {IconCheck}
          <span>{saveSuccess}</span>
        </div>
      ) : null}

      {loading ? (
        <ProducaoSkeleton label="Carregando ramos internos…" />
      ) : (
        <div className="detail-sections">
          <section className="surface-card" aria-labelledby="novo-ramo-heading">
            <div>
              <h2 id="novo-ramo-heading" className="surface-card-title">
                Adicionar código de Ramo Interno
              </h2>
              <p className="surface-card-desc">
                Inclua os códigos da lista oficial do Bradesco e salve para aplicá-los na
                classificação do Prêmio Aceito.
              </p>
            </div>

            <form
              className="filter-toolbar"
              style={{ marginBottom: 0, alignItems: 'flex-end' }}
              onSubmit={handleAdicionar}
            >
              <div className="field" style={{ flex: '0 1 200px' }}>
                <label htmlFor={codigoInputId} className="field-label">
                  Código do ramo
                </label>
                <input
                  id={codigoInputId}
                  type="text"
                  inputMode="numeric"
                  className="input"
                  placeholder="Ex.: 114"
                  value={novoCodigo}
                  disabled={saving}
                  onChange={(e) => setNovoCodigo(e.target.value)}
                />
              </div>

              <div className="field" style={{ flex: '0 1 240px' }}>
                <label htmlFor={produtoSelectId} className="field-label">
                  Produto
                </label>
                <select
                  id={produtoSelectId}
                  className="select"
                  value={novoProduto}
                  disabled={saving}
                  onChange={(e) => setNovoProduto(e.target.value as ProdutoRamoInterno)}
                >
                  {PRODUTOS_RAMO_INTERNO_OPCOES.map((opt) => (
                    <option key={opt.valor} value={opt.valor}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <button type="submit" className="btn btn-secondary btn-sm" disabled={saving}>
                {IconPlus}
                <span>Adicionar</span>
              </button>
            </form>
          </section>

          <section className="surface-card" aria-labelledby="tabela-ramos-heading">
            <div className="detail-card-head">
              <div>
                <h2 id="tabela-ramos-heading" className="surface-card-title">
                  De-para cadastrado ({itens.length})
                </h2>
                <p className="surface-card-desc">
                  Altere o produto de qualquer código existente e clique em Salvar alterações.
                </p>
              </div>
              {temAlteracoes ? (
                <span className="badge badge-warn">Alterações não salvas</span>
              ) : null}
            </div>

            {itens.length === 0 ? (
              <p className="chart-note">
                Nenhum ramo interno cadastrado ainda. Adicione o primeiro código acima.
              </p>
            ) : (
              <div className="table-wrap">
                <div className="table-scroll">
                  <table role="table" className="data-table tabela-bloco-movel" style={{ minWidth: 0 }}>
                    <caption className="sr-only">
                      Tabela de de-para de códigos de Ramo Interno por produto
                    </caption>
                    <thead role="rowgroup">
                      <tr role="row">
                        <th role="columnheader" scope="col">Código</th>
                        <th role="columnheader" scope="col">Produto</th>
                        <th role="columnheader" scope="col">Situação</th>
                      </tr>
                    </thead>
                    <tbody role="rowgroup">
                      {itens.map((item) => {
                        const ehNovo = !(item.codigo in originais);
                        const foiAlterado = !ehNovo && originais[item.codigo] !== item.produto;
                        return (
                          <tr role="row" key={item.codigo}>
                            <td role="cell" className="tabular" data-rotulo="Código">
                              <strong>{item.codigo}</strong>
                            </td>
                            <td role="cell" data-rotulo="Produto">
                              <select
                                aria-label={`Produto do ramo ${item.codigo}`}
                                className="select select-compact"
                                value={item.produto}
                                disabled={saving}
                                onChange={(e) =>
                                  handleAlterarProduto(
                                    item.codigo,
                                    e.target.value as ProdutoRamoInterno,
                                  )
                                }
                              >
                                {PRODUTOS_RAMO_INTERNO_OPCOES.map((opt) => (
                                  <option key={opt.valor} value={opt.valor}>
                                    {opt.label}
                                  </option>
                                ))}
                              </select>
                            </td>
                            <td
                              role="cell"
                              className={ehNovo ? 'bloco-acoes' : undefined}
                              data-rotulo="Situação"
                            >
                              <div className="row-actions">
                                {ehNovo ? (
                                  <>
                                    <span className="badge badge-warn">Novo</span>
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={saving}
                                      onClick={() => handleRemoverRascunho(item.codigo)}
                                    >
                                      Remover
                                    </button>
                                  </>
                                ) : foiAlterado ? (
                                  <span className="badge badge-warn">
                                    Alterado (antes: {PRODUTO_RAMO_INTERNO_LABEL[originais[item.codigo]!]})
                                  </span>
                                ) : (
                                  <span className="badge badge-success">Salvo</span>
                                )}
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
    </AppShell>
  );
}
