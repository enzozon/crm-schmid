import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import {
  TROCA_POR_CORRETOR_TIPOS,
  aprovarPreAprovadosRevisao,
  avisoPedidos,
  decidirItemRevisao,
  desfazerItemRevisao,
  formatarErroFila,
  getTipoRevisaoLabel,
  listFilaRevisao,
  type AcaoRevisao,
  type DecisaoEntrada,
  type ItemRevisao,
  rotuloAcaoRevisao,
} from '../../api/baseCorretores';
import { ApiError, listCorretores } from '../../api/client';
import type { CorretorResumo } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconClose, IconSearch } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { BaseCorretoresSubnav } from '../../components/baseCorretores/BaseCorretoresSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import './baseCorretores.css';

const POR_PAGINA = 50;

const DECISAO_BADGE: Record<AcaoRevisao, { label: string; className: string }> = {
  aprovar: { label: 'Aprovado', className: 'badge badge-success' },
  trocar: { label: 'Trocado', className: 'badge badge-warn' },
  nova: { label: 'Nova', className: 'badge' },
  ignorar: { label: 'Ignorado', className: 'badge badge-neutral' },
};

interface DecisaoSessao {
  acao: AcaoRevisao;
  decisao: string;
}

interface FeedbackToast {
  id: number;
  kind: 'success' | 'error';
  text: string;
  hint?: string;
  undoItemId?: number;
}

function getScoreTone(score: number): 'high' | 'mid' | 'low' {
  if (score >= 92) return 'high';
  if (score >= 75) return 'mid';
  return 'low';
}

interface TrocarModalProps {
  item: ItemRevisao | null;
  submitting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (payload: { corretor_id?: string; valor?: string }) => void;
  onUnauthorized: () => void;
}

function TrocarItemModal({
  item,
  submitting,
  error,
  onClose,
  onConfirm,
  onUnauthorized,
}: TrocarModalProps) {
  const porCorretor = item ? TROCA_POR_CORRETOR_TIPOS.has(item.tipo) : false;

  const [busca, setBusca] = useState('');
  const [corretores, setCorretores] = useState<CorretorResumo[]>([]);
  const [loadingBusca, setLoadingBusca] = useState(false);
  const [selectedId, setSelectedId] = useState('');
  const [activeId, setActiveId] = useState('');
  const [valorManual, setValorManual] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const searchId = useId();
  const listboxId = useId();
  const valorId = useId();
  const optionRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    if (!item || !porCorretor) {
      return;
    }

    let active = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoadingBusca(true);
      listCorretores({ busca: busca.trim() || undefined, porPagina: 10 }, controller.signal)
        .then((res) => {
          if (!active) return;
          setCorretores(res.itens);
        })
        .catch((err: unknown) => {
          if (!active) return;
          if (err instanceof DOMException && err.name === 'AbortError') return;
          if (err instanceof ApiError && err.status === 401) {
            onUnauthorized();
          }
        })
        .finally(() => {
          if (!active) return;
          setLoadingBusca(false);
        });
    }, 200);

    return () => {
      active = false;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [item, porCorretor, busca, onUnauthorized]);

  const currentActiveIndex = useMemo(() => {
    if (!activeId) return -1;
    return corretores.findIndex((c) => c.id === activeId);
  }, [corretores, activeId]);

  const tabStopIndex = useMemo(() => {
    if (corretores.length === 0) return -1;
    if (currentActiveIndex >= 0) return currentActiveIndex;
    if (selectedId) {
      const selectedIdx = corretores.findIndex((c) => c.id === selectedId);
      if (selectedIdx >= 0) return selectedIdx;
    }
    return 0;
  }, [corretores, currentActiveIndex, selectedId]);

  const activeOptionId =
    currentActiveIndex >= 0 && corretores[currentActiveIndex]
      ? `${listboxId}-opt-${corretores[currentActiveIndex].id}`
      : undefined;

  const focusOptionAt = (index: number) => {
    const target = corretores[index];
    if (!target) return;
    setActiveId(target.id);
    optionRefs.current[target.id]?.focus();
  };

  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (corretores.length > 0) {
        focusOptionAt(0);
      }
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (corretores.length > 0) {
        focusOptionAt(corretores.length - 1);
      }
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (!submitting) {
        onClose();
      }
    }
  };

  const handleListboxKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (!submitting) {
        onClose();
      }
      return;
    }

    if (corretores.length === 0) {
      return;
    }

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      const nextIdx = currentActiveIndex < 0 ? 0 : (currentActiveIndex + 1) % corretores.length;
      focusOptionAt(nextIdx);
      return;
    }

    if (event.key === 'ArrowUp') {
      event.preventDefault();
      const nextIdx =
        currentActiveIndex < 0
          ? corretores.length - 1
          : (currentActiveIndex - 1 + corretores.length) % corretores.length;
      focusOptionAt(nextIdx);
      return;
    }

    if (event.key === 'Home') {
      event.preventDefault();
      focusOptionAt(0);
      return;
    }

    if (event.key === 'End') {
      event.preventDefault();
      focusOptionAt(corretores.length - 1);
      return;
    }

    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      const targetIndex = currentActiveIndex >= 0 ? currentActiveIndex : tabStopIndex;
      const target = targetIndex >= 0 ? corretores[targetIndex] : undefined;
      if (target) {
        setActiveId(target.id);
        setSelectedId(target.id);
        setLocalError(null);
      }
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLocalError(null);

    if (porCorretor) {
      if (!selectedId) {
        setLocalError('Selecione uma corretora da base.');
        return;
      }
      onConfirm({ corretor_id: selectedId });
      return;
    }

    const limpo = valorManual.trim();
    if (!limpo) {
      setLocalError('Informe o CNPJ ou número SUSEP.');
      return;
    }
    onConfirm({ valor: limpo });
  };

  const displayError = localError ?? error;

  return (
    <ModalDialog
      open={item !== null}
      title={porCorretor ? 'Trocar corretora vinculada' : 'Informar CNPJ ou SUSEP'}
      description={item ? `Item #${item.id}: ${item.resumo}` : undefined}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={submitting}
            onClick={onClose}
          >
            Cancelar
          </button>
          <button
            type="submit"
            form="form-trocar-revisao"
            className="btn btn-primary"
            disabled={submitting}
          >
            {submitting ? 'Salvando…' : 'Confirmar troca'}
          </button>
        </>
      }
    >
      <form id="form-trocar-revisao" className="form-stack" onSubmit={handleSubmit}>
        {porCorretor ? (
          <>
            <div className="field">
              <label htmlFor={searchId} className="field-label">
                Buscar corretora na base
              </label>
              <div className="search-wrap">
                <span className="search-wrap-icon">{IconSearch}</span>
                <input
                  id={searchId}
                  type="search"
                  className="input"
                  placeholder="Digite nome ou CNPJ…"
                  aria-controls={listboxId}
                  aria-activedescendant={activeOptionId}
                  value={busca}
                  onChange={(event) => setBusca(event.target.value)}
                  onKeyDown={handleSearchKeyDown}
                />
              </div>
            </div>

            <div
              id={listboxId}
              className="revisao-picker-list"
              role="listbox"
              aria-label="Corretoras encontradas"
              aria-activedescendant={activeOptionId}
              tabIndex={-1}
              onKeyDown={handleListboxKeyDown}
            >
              {loadingBusca ? (
                <div className="revisao-picker-empty">Buscando corretoras…</div>
              ) : corretores.length === 0 ? (
                <div className="revisao-picker-empty">Nenhuma corretora encontrada.</div>
              ) : (
                corretores.map((corr, index) => {
                  const isSelected = selectedId === corr.id;
                  const optionId = `${listboxId}-opt-${corr.id}`;
                  return (
                    <button
                      key={corr.id}
                      id={optionId}
                      ref={(el) => {
                        optionRefs.current[corr.id] = el;
                      }}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      tabIndex={index === tabStopIndex ? 0 : -1}
                      className={
                        isSelected ? 'revisao-picker-item selected' : 'revisao-picker-item'
                      }
                      onFocus={() => setActiveId(corr.id)}
                      onClick={() => {
                        setActiveId(corr.id);
                        setSelectedId(corr.id);
                        setLocalError(null);
                      }}
                    >
                      <span className="revisao-picker-name">{corr.nome}</span>
                      <span className="revisao-picker-doc mono">
                        {corr.documento ?? 'Sem documento'}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </>
        ) : (
          <div className="field">
            <label htmlFor={valorId} className="field-label">
              CNPJ ou número SUSEP
            </label>
            <input
              id={valorId}
              type="text"
              className="input mono"
              placeholder="00.000.000/0000-00"
              maxLength={30}
              value={valorManual}
              onChange={(event) => {
                setValorManual(event.target.value);
                setLocalError(null);
              }}
            />
          </div>
        )}

        {displayError ? (
          <p className="field-error" role="alert">
            {IconAlert}
            <span>{displayError}</span>
          </p>
        ) : null}
      </form>
    </ModalDialog>
  );
}

export function BaseCorretoresRevisaoPage() {
  useDocumentTitle('Fila de revisão · Base de Corretores');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = user?.papel === 'gestor';

  const [abas, setAbas] = useState<Record<string, number>>({});
  const [itens, setItens] = useState<ItemRevisao[]>([]);
  const [total, setTotal] = useState(0);
  const [tipoFiltro, setTipoFiltro] = useState<string>('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [settledQueryKey, setSettledQueryKey] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [readOnlyRestricted, setReadOnlyRestricted] = useState(false);

  const [decisoesSessao, setDecisoesSessao] = useState<Record<number, DecisaoSessao>>({});
  const [busyItemIds, setBusyItemIds] = useState<ReadonlySet<number>>(() => new Set());
  const busyItemIdsRef = useRef<Set<number>>(new Set());
  const [batchBusy, setBatchBusy] = useState(false);
  const [feedback, setFeedback] = useState<FeedbackToast | null>(null);
  const feedbackSeqRef = useRef(0);
  const lastFocusedFeedbackIdRef = useRef<number | null>(null);
  const toastRef = useRef<HTMLDivElement | null>(null);
  const undoButtonRef = useRef<HTMLButtonElement | null>(null);
  const toastMessageId = useId();

  const [trocarItem, setTrocarItem] = useState<ItemRevisao | null>(null);
  const [trocarError, setTrocarError] = useState<string | null>(null);
  const [confirmarLoteAberto, setConfirmarLoteAberto] = useState(false);

  const showFeedback = useCallback((next: Omit<FeedbackToast, 'id'>) => {
    feedbackSeqRef.current += 1;
    setFeedback({ id: feedbackSeqRef.current, ...next });
  }, []);

  const feedbackId = feedback?.id ?? null;
  const hasUndoAction = feedback?.undoItemId !== undefined;

  useEffect(() => {
    if (feedbackId === null || trocarItem !== null) {
      return;
    }
    if (lastFocusedFeedbackIdRef.current === feedbackId) {
      return;
    }
    lastFocusedFeedbackIdRef.current = feedbackId;
    if (hasUndoAction && undoButtonRef.current && !undoButtonRef.current.disabled) {
      undoButtonRef.current.focus();
    } else if (toastRef.current) {
      toastRef.current.focus();
    }
  }, [feedbackId, hasUndoAction, trocarItem]);

  const queryKey = JSON.stringify({ tipoFiltro, pagina, reloadKey });
  const queryKeyRef = useRef(queryKey);
  const loading = settledQueryKey !== queryKey;

  useEffect(() => {
    queryKeyRef.current = queryKey;
  }, [queryKey]);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    let active = true;
    let redirected = false;
    const controller = new AbortController();

    listFilaRevisao(
      {
        tipo: tipoFiltro || undefined,
        pagina,
        porPagina: POR_PAGINA,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return;
        const maxPagina = Math.max(1, Math.ceil(res.total / POR_PAGINA));
        if (pagina > maxPagina) {
          redirected = true;
          setAbas(res.abas);
          setTotal(res.total);
          setDecisoesSessao({});
          setSettledQueryKey(null);
          setPagina(maxPagina);
          return;
        }
        setAbas(res.abas);
        setItens(res.itens);
        setTotal(res.total);
        setDecisoesSessao((prev) => {
          const idsAtuais = new Set(res.itens.map((it) => it.id));
          let mudou = false;
          const next: Record<number, DecisaoSessao> = {};
          for (const [k, v] of Object.entries(prev)) {
            const id = Number(k);
            if (idsAtuais.has(id)) {
              next[id] = v;
            } else {
              mudou = true;
            }
          }
          return mudou ? next : prev;
        });
        setPageError(null);
        setReadOnlyRestricted(false);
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
        if (error instanceof ApiError && error.status === 403 && !isGestor) {
          setReadOnlyRestricted(true);
          setPageError(null);
          return;
        }
        setPageError('Não foi possível carregar a fila de revisão.');
      })
      .finally(() => {
        if (!active || redirected) return;
        setSettledQueryKey(queryKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [tipoFiltro, pagina, reloadKey, queryKey, isGestor, handleUnauthorized]);

  const totalGeral = useMemo(
    () => Object.values(abas).reduce((acc, n) => acc + n, 0),
    [abas],
  );

  const tiposOrdenados = useMemo(
    () =>
      Object.entries(abas)
        .filter(([, count]) => count > 0)
        .sort(([a], [b]) => a.localeCompare(b)),
    [abas],
  );

  const preAprovadosNaPagina = useMemo(
    () => itens.filter((it) => it.pre_aprovado && !decisoesSessao[it.id]).length,
    [itens, decisoesSessao],
  );

  const handleSelectTipo = (novoTipo: string) => {
    setTipoFiltro(novoTipo);
    setPagina(1);
    setDecisoesSessao({});
  };

  const markItemBusy = useCallback((id: number) => {
    busyItemIdsRef.current.add(id);
    setBusyItemIds((prev) => {
      if (prev.has(id)) return prev;
      const next = new Set(prev);
      next.add(id);
      return next;
    });
  }, []);

  const unmarkItemBusy = useCallback((id: number) => {
    busyItemIdsRef.current.delete(id);
    setBusyItemIds((prev) => {
      if (!prev.has(id)) return prev;
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
  }, []);

  const executarDecisao = async (
    item: ItemRevisao,
    acao: AcaoRevisao,
    extra?: { corretor_id?: string; valor?: string },
  ) => {
    if (!isGestor || busyItemIdsRef.current.has(item.id)) return;
    markItemBusy(item.id);
    setFeedback(null);
    if (acao === 'trocar') {
      setTrocarError(null);
    }

    const candidatoExplicito =
      acao === 'aprovar' && !item.pre_aprovado && TROCA_POR_CORRETOR_TIPOS.has(item.tipo)
        ? item.candidato
        : null;

    const payload: DecisaoEntrada = candidatoExplicito
      ? {
          acao: 'trocar',
          corretor_id: candidatoExplicito.corretor_id,
        }
      : {
          acao,
          corretor_id: extra?.corretor_id,
          valor: extra?.valor,
        };

    const requestQueryKey = queryKeyRef.current;

    try {
      const res = await decidirItemRevisao(item.id, payload);
      if (queryKeyRef.current === requestQueryKey) {
        setDecisoesSessao((prev) => ({
          ...prev,
          [item.id]: { acao, decisao: res.decisao },
        }));
        setAbas((prev) => {
          const atual = prev[item.tipo] ?? 0;
          if (atual <= 0) return prev;
          return { ...prev, [item.tipo]: atual - 1 };
        });
        setTotal((prev) => Math.max(0, prev - 1));
      } else {
        setReloadKey((prev) => prev + 1);
      }
      setTrocarItem((prev) => (prev?.id === item.id ? null : prev));
      showFeedback({
        kind: 'success',
        text: `Item #${item.id}: ${DECISAO_BADGE[acao].label.toLowerCase()} com sucesso. ${avisoPedidos(res)}`.trim(),
        hint:
          res.pedidos_concluidos > 0
            ? 'Você pode desfazer em até 90 dias, mas isso não reabre pedido concluído.'
            : 'Você pode desfazer em até 90 dias.',
        undoItemId: item.id,
      });
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      const msg =
        error instanceof ApiError
          ? formatarErroFila(error.detail, 'Não foi possível registrar a decisão.')
          : 'Não foi possível registrar a decisão.';
      if (acao === 'trocar') {
        setTrocarError(msg);
      } else {
        showFeedback({ kind: 'error', text: msg });
      }
    } finally {
      unmarkItemBusy(item.id);
    }
  };

  const handleDesfazer = async (itemId: number) => {
    if (!isGestor || busyItemIdsRef.current.has(itemId)) return;
    markItemBusy(itemId);

    try {
      await desfazerItemRevisao(itemId);
      setDecisoesSessao((prev) => {
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
      showFeedback({
        kind: 'success',
        text: `Decisão do item #${itemId} desfeita.`,
      });
      setReloadKey((prev) => prev + 1);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      const msg =
        error instanceof ApiError
          ? formatarErroFila(error.detail, 'Não foi possível desfazer a decisão.')
          : 'Não foi possível desfazer a decisão.';
      showFeedback({ kind: 'error', text: msg });
    } finally {
      unmarkItemBusy(itemId);
    }
  };

  const handleAprovarPreAprovados = async () => {
    if (!isGestor || batchBusy) return;
    setBatchBusy(true);
    setFeedback(null);

    try {
      const res = await aprovarPreAprovadosRevisao();
      const resumoErros =
        res.erros.length > 0 ? ` (${res.erros.length} com erro não aplicados)` : '';
      setConfirmarLoteAberto(false);
      showFeedback({
        kind: 'success',
        text:
          res.aplicados > 0
            ? `${res.aplicados} ${res.aplicados === 1 ? 'item pré-aprovado confirmado' : 'itens pré-aprovados confirmados'}${resumoErros}.`
            : `Nenhum item pré-aprovado pendente${resumoErros}.`,
      });
      setDecisoesSessao({});
      setPagina(1);
      setReloadKey((prev) => prev + 1);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        setConfirmarLoteAberto(false);
        handleUnauthorized();
        return;
      }
      const msg =
        error instanceof ApiError
          ? formatarErroFila(error.detail, 'Não foi possível aprovar os pré-aprovados.')
          : 'Não foi possível aprovar os pré-aprovados.';
      setConfirmarLoteAberto(false);
      showFeedback({ kind: 'error', text: msg });
    } finally {
      setBatchBusy(false);
    }
  };

  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const decisoesNaPagina = useMemo(
    () => itens.filter((it) => Boolean(decisoesSessao[it.id])).length,
    [itens, decisoesSessao],
  );
  const pendentesNaPagina = itens.length - decisoesNaPagina;
  const temItensAposPagina =
    decisoesNaPagina > 0 && total > (pagina - 1) * POR_PAGINA + pendentesNaPagina;
  const paginaForaDoLimite = pagina > totalPaginas;
  const mostrarPaginacao = total > POR_PAGINA || pagina > 1 || temItensAposPagina;
  const inicioRegistro = total === 0 || paginaForaDoLimite ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fimRegistro = paginaForaDoLimite ? 0 : Math.min(total, pagina * POR_PAGINA);

  const handlePaginaAnterior = () => {
    const destino = Math.min(totalPaginas, Math.max(1, pagina - 1));
    setDecisoesSessao({});
    if (destino !== pagina) {
      setPagina(destino);
    } else {
      setReloadKey((prev) => prev + 1);
    }
  };

  const handleProximaPagina = () => {
    setDecisoesSessao({});
    if (decisoesNaPagina > 0) {
      const destino = Math.min(pagina, totalPaginas);
      if (destino !== pagina) {
        setPagina(destino);
      } else {
        setReloadKey((prev) => prev + 1);
      }
      return;
    }
    setPagina((prev) => Math.min(totalPaginas, prev + 1));
  };

  return (
    <AppShell sectionTitle="Fila de revisão" wide>
      <div className="base-nova">
      <div className="page-header base-page-header">
        <div>
          <h1 className="page-title">Fila de revisão</h1>
          <p className="page-desc">
            Itens pendentes após as regras automáticas. Aprovação em lote para pré-aprovados e
            decisão individual para casos ambíguos.
          </p>
        </div>
      </div>

      <BaseCorretoresSubnav />

      {!isGestor ? (
        <div className="alert alert-warn" role="status" style={{ marginBottom: '14px' }}>
          {IconAlert}
          <span>Modo somente leitura — apenas gestores podem decidir itens da fila.</span>
        </div>
      ) : (
        <div className="revisao-pre-banner">
          <div className="revisao-pre-banner-copy">
            <div className="revisao-pre-banner-head">
              <span className="badge badge-success">★ Pré-aprovados</span>
              <strong className="revisao-pre-banner-title">
                {preAprovadosNaPagina > 0
                  ? `${preAprovadosNaPagina} ${preAprovadosNaPagina === 1 ? 'item pré-aprovado' : 'itens pré-aprovados'} nesta página`
                  : 'Aprovação em lote para itens de alta confiança'}
              </strong>
            </div>
            <p className="revisao-pre-banner-desc">
              Matches por nome com score ≥ 92 e candidato único podem ser confirmados de uma vez.
            </p>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={batchBusy || loading || totalGeral === 0}
            onClick={() => setConfirmarLoteAberto(true)}
          >
            {IconCheck}
            <span>
              {batchBusy ? 'Aprovando…' : 'Aprovar todos os pré-aprovados'}
            </span>
          </button>
        </div>
      )}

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

      {readOnlyRestricted ? (
        <div className="table-wrap">
          <div className="empty-state">
            <h2 className="empty-title">Visualização restrita à gestão</h2>
            <p className="empty-desc">
              A fila de revisão é gerida apenas por usuários com perfil Gestor.
            </p>
          </div>
        </div>
      ) : (
        <>
          <div className="chip-bar" role="group" aria-label="Filtrar fila por tipo">
            <button
              type="button"
              aria-pressed={tipoFiltro === ''}
              className="chip"
              onClick={() => handleSelectTipo('')}
            >
              <span>Todos</span>
              <span className="chip-count">{pageError ? '—' : totalGeral}</span>
            </button>

            {tiposOrdenados.map(([tipo, count]) => {
              const selected = tipoFiltro === tipo;
              return (
                <button
                  key={tipo}
                  type="button"
                  aria-pressed={selected}
                  className="chip"
                  onClick={() => handleSelectTipo(tipo)}
                >
                  <span>{getTipoRevisaoLabel(tipo)}</span>
                  <span className="chip-count">{count}</span>
                </button>
              );
            })}
          </div>

          {!pageError || loading ? (
          <div className="table-wrap">
            {loading ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando fila de revisão…</p>
              </div>
            ) : itens.length === 0 ? (
              <div className="empty-state">
                <h2 className="empty-title">Nenhum item pendente</h2>
                <p className="empty-desc">
                  {tipoFiltro
                    ? 'Não há pendências para este tipo no momento.'
                    : 'Todos os itens da fila de revisão foram resolvidos.'}
                </p>
                {tipoFiltro ? (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => handleSelectTipo('')}
                  >
                    Ver todos os tipos
                  </button>
                ) : null}
              </div>
            ) : (
              <>
                <div className="table-scroll">
                  <table role="table" className="data-table revisao-table tabela-bloco-movel">
                    <caption className="sr-only">Itens pendentes na fila de revisão</caption>
                    <thead role="rowgroup">
                      <tr role="row">
                        <th role="columnheader" scope="col">Item</th>
                        <th role="columnheader" scope="col">Origem / Resumo</th>
                        <th role="columnheader" scope="col">Principal candidato</th>
                        <th role="columnheader" scope="col">Score</th>
                        {isGestor ? (
                          <th role="columnheader" scope="col" className="revisao-col-acoes">
                            Decisão
                          </th>
                        ) : null}
                      </tr>
                    </thead>
                    <tbody role="rowgroup">
                      {itens.map((item) => {
                        const decisao = decisoesSessao[item.id];
                        const isBusy = busyItemIds.has(item.id) || batchBusy;
                        const score = item.candidato?.score;

                        return (
                          <tr
                            role="row"
                            key={item.id}
                            className={decisao ? 'revisao-row-decided' : undefined}
                          >
                            <td role="cell" className="revisao-col-item" data-rotulo="Item">
                              <div className="revisao-item-meta">
                                <span className="mono revisao-item-id">#{item.id}</span>
                                <span className="badge badge-neutral">
                                  {getTipoRevisaoLabel(item.tipo)}
                                </span>
                                {item.pre_aprovado ? (
                                  <span className="badge badge-success">★ Pré</span>
                                ) : null}
                              </div>
                            </td>

                            <td role="cell" className="revisao-col-resumo" data-rotulo="Origem / resumo">
                              <div className="revisao-resumo-text">{item.resumo}</div>
                              {item.corretor_nome ? (
                                <div className="revisao-resumo-sub">{item.corretor_nome}</div>
                              ) : null}
                            </td>

                            <td role="cell" data-rotulo="Principal candidato">
                              {item.candidato ? (
                                <div className="revisao-cand-name">
                                  {item.candidato.nome ?? item.candidato.corretor_id}
                                </div>
                              ) : (
                                <span className="revisao-muted">Sem candidato</span>
                              )}
                            </td>

                            <td role="cell" className="revisao-col-score" data-rotulo="Score">
                              {score !== null && score !== undefined ? (
                                <div className="revisao-score-row">
                                  <div className="revisao-score-bar" aria-hidden="true">
                                    <div
                                      className={`revisao-score-fill ${getScoreTone(score)}`}
                                      style={{ width: `${Math.min(100, Math.max(0, score))}%` }}
                                    />
                                  </div>
                                  <span className="tabular revisao-score-val">
                                    {Math.round(score)}%
                                  </span>
                                </div>
                              ) : (
                                <span className="revisao-muted">—</span>
                              )}
                            </td>

                            {isGestor ? (
                              <td role="cell" className="revisao-col-acoes bloco-acoes" data-rotulo="Decisão">
                                {decisao ? (
                                  <div className="revisao-actions-cell">
                                    <span className={DECISAO_BADGE[decisao.acao].className}>
                                      {DECISAO_BADGE[decisao.acao].label}
                                    </span>
                                  </div>
                                ) : (
                                  <div className="revisao-actions-cell">
                                    {rotuloAcaoRevisao(item.tipo, 'aprovar') ? (
                                    <button
                                      type="button"
                                      className="btn btn-primary btn-sm"
                                      disabled={isBusy}
                                      onClick={() => executarDecisao(item, 'aprovar')}
                                    >
                                      {rotuloAcaoRevisao(item.tipo, 'aprovar')}
                                    </button>
                                    ) : null}
                                    {rotuloAcaoRevisao(item.tipo, 'trocar') ? (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={isBusy}
                                      onClick={() => {
                                        setTrocarError(null);
                                        setTrocarItem(item);
                                      }}
                                    >
                                      {rotuloAcaoRevisao(item.tipo, 'trocar')}
                                    </button>
                                    ) : null}
                                    {rotuloAcaoRevisao(item.tipo, 'nova') ? (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={isBusy}
                                      onClick={() => executarDecisao(item, 'nova')}
                                    >
                                      {rotuloAcaoRevisao(item.tipo, 'nova')}
                                    </button>
                                    ) : null}
                                    {rotuloAcaoRevisao(item.tipo, 'ignorar') ? (
                                    <button
                                      type="button"
                                      className="btn btn-ghost btn-sm"
                                      disabled={isBusy}
                                      onClick={() => executarDecisao(item, 'ignorar')}
                                    >
                                      {rotuloAcaoRevisao(item.tipo, 'ignorar')}
                                    </button>
                                    ) : null}
                                  </div>
                                )}
                              </td>
                            ) : null}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {mostrarPaginacao ? (
                  <div className="pagination-bar" aria-label="Paginação da fila de revisão">
                    <span className="tabular">
                      {paginaForaDoLimite
                        ? total > 0
                          ? `Restam ${total} pendentes`
                          : 'Nenhum item pendente'
                        : `Mostrando ${inicioRegistro}–${fimRegistro} de ${total}`}
                    </span>
                    <div className="pagination-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={pagina <= 1}
                        onClick={handlePaginaAnterior}
                      >
                        Anterior
                      </button>
                      <span className="tabular">
                        {paginaForaDoLimite
                          ? `Página ${pagina} (máx. ${totalPaginas})`
                          : `Página ${pagina} de ${totalPaginas}`}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={pagina >= totalPaginas && !temItensAposPagina}
                        onClick={handleProximaPagina}
                      >
                        Próxima
                      </button>
                    </div>
                  </div>
                ) : null}
              </>
            )}
          </div>
          ) : null}
        </>
      )}

      </div>

      <div className="revisao-toast-region">
        {feedback ? (
          <div
            key={feedback.id}
            ref={toastRef}
            tabIndex={-1}
            className={
              feedback.kind === 'error'
                ? 'revisao-toast revisao-toast-error'
                : 'revisao-toast revisao-toast-success'
            }
            role={feedback.kind === 'error' ? 'alert' : 'status'}
            aria-live={feedback.kind === 'error' ? 'assertive' : 'polite'}
            aria-atomic="true"
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.preventDefault();
                setFeedback(null);
              }
            }}
          >
            <span className="revisao-toast-icon">
              {feedback.kind === 'error' ? IconAlert : IconCheck}
            </span>
            <div id={toastMessageId} className="revisao-toast-body">
              <span className="revisao-toast-text">{feedback.text}</span>
              {feedback.hint ? (
                <span className="revisao-toast-hint">{feedback.hint}</span>
              ) : null}
            </div>
            <div className="revisao-toast-actions">
              {isGestor && feedback.undoItemId !== undefined ? (
                <button
                  ref={undoButtonRef}
                  type="button"
                  className="btn btn-secondary btn-sm revisao-toast-undo"
                  aria-describedby={toastMessageId}
                  disabled={busyItemIds.has(feedback.undoItemId) || batchBusy}
                  onClick={() => {
                    if (feedback.undoItemId !== undefined) {
                      void handleDesfazer(feedback.undoItemId);
                    }
                  }}
                >
                  {busyItemIds.has(feedback.undoItemId) ? 'Desfazendo…' : 'Desfazer'}
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-ghost btn-sm revisao-toast-close"
                aria-label="Fechar aviso"
                onClick={() => setFeedback(null)}
              >
                {IconClose}
              </button>
            </div>
          </div>
        ) : null}
      </div>

      {isGestor ? (
        <>
          <ModalDialog
            open={confirmarLoteAberto}
            title="Aprovar todos os pré-aprovados?"
            description="Todos os itens pré-aprovados pendentes na fila serão confirmados de uma vez."
            onClose={() => {
              if (!batchBusy) {
                setConfirmarLoteAberto(false);
              }
            }}
            footer={
              <>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={batchBusy}
                  onClick={() => setConfirmarLoteAberto(false)}
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={batchBusy}
                  onClick={() => {
                    void handleAprovarPreAprovados();
                  }}
                >
                  {batchBusy ? 'Aprovando…' : 'Confirmar aprovação'}
                </button>
              </>
            }
          >
            <p className="revisao-pre-banner-desc">
              {preAprovadosNaPagina > 0
                ? `Matches por nome com score ≥ 92 e candidato único (${preAprovadosNaPagina} ${preAprovadosNaPagina === 1 ? 'item nesta página' : 'itens nesta página'}). Você pode desfazer cada decisão individualmente em até 90 dias.`
                : 'Matches por nome com score ≥ 92 e candidato único. Você pode desfazer cada decisão individualmente em até 90 dias.'}
            </p>
          </ModalDialog>

          <TrocarItemModal
            key={trocarItem?.id ?? 'closed'}
            item={trocarItem}
            submitting={trocarItem !== null && busyItemIds.has(trocarItem.id)}
            error={trocarError}
            onClose={() => {
              setTrocarItem(null);
              setTrocarError(null);
            }}
            onConfirm={(payload) => {
              if (trocarItem) {
                void executarDecisao(trocarItem, 'trocar', payload);
              }
            }}
            onUnauthorized={handleUnauthorized}
          />
        </>
      ) : null}
    </AppShell>
  );
}
