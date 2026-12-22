import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { getFichaBaseCorretor, type FichaBase } from '../api/baseCorretores';
import {
  ApiError,
  editarCorretor,
  getCorretor,
  getDadosBancarios,
  gravarDadosBancarios,
  listInteracoes,
  listResponsaveis,
  registrarInteracao,
  trocarResponsavel,
} from '../api/client';
import {
  ETAPA_BADGE_CLASS,
  ETAPA_LABEL,
  ETAPAS_CORRETOR,
  podeGerirCarteira,
  TIPO_CONTA_LABEL,
  TIPO_INTERACAO_LABEL,
  TIPO_PESSOA_LABEL,
  TIPOS_CONTA,
  TIPOS_INTERACAO,
  type Corretor,
  type DadosBancarios,
  type DadosBancariosIn,
  type EtapaCorretor,
  type Interacao,
  type ResponsavelOut,
  type TipoConta,
  type TipoInteracao,
  type TitularTipo,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { NovoPedidoEquipeDialog } from '../components/cadastros/NovoPedidoEquipeDialog';
import { CorretorFormModal } from '../components/CorretorFormModal';
import {
  IconAlert,
  IconArrowLeft,
  IconCheck,
  IconEdit,
  IconWarning,
} from '../components/Icons';
import { ModalDialog } from '../components/ModalDialog';
import {
  FichaAgendaVisitasCard,
  FichaContatosCard,
  FichaSeguradorasSection,
} from '../components/baseCorretores/FichaBaseSecoes';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';
import {
  formatarCep,
  formatarCnpj,
  formatarData,
  formatarDataHora,
  formatarDocumento,
  soDigitos,
  validarBancoCompe,
  validarCnpj,
} from '../utils/documentos';

type ActiveTab = 'dados' | 'interacoes' | 'bancario';

const INTERACOES_POR_PAGINA = 25;
const MAX_RESUMO_LEN = 2000;

interface CorretorPageProps {
  corretorId: string;
}

interface BancarioFormState {
  titular_tipo: TitularTipo;
  titular_razao_social: string;
  titular_cnpj: string;
  banco: string;
  agencia: string;
  conta: string;
  tipo_conta: TipoConta | '';
  pix: string;
}

function emptyBancarioForm(): BancarioFormState {
  return {
    titular_tipo: 'corretor',
    titular_razao_social: '',
    titular_cnpj: '',
    banco: '',
    agencia: '',
    conta: '',
    tipo_conta: '',
    pix: '',
  };
}

function bancarioFormFromData(data: DadosBancarios | null): BancarioFormState {
  if (!data) {
    return emptyBancarioForm();
  }
  return {
    titular_tipo: data.titular_tipo,
    titular_razao_social: data.titular_razao_social ?? '',
    titular_cnpj: data.titular_cnpj ? formatarCnpj(data.titular_cnpj) : '',
    banco: data.banco ?? '',
    agencia: data.agencia ?? '',
    conta: data.conta ?? '',
    tipo_conta: data.tipo_conta ?? '',
    pix: data.pix ?? '',
  };
}

function optionalText(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function veioDaBase(stateFrom: string | undefined): boolean {
  if (stateFrom && stateFrom.startsWith('/base-corretores')) {
    return true;
  }
  if (typeof document !== 'undefined' && document.referrer) {
    try {
      const refUrl = new URL(document.referrer);
      if (refUrl.pathname.startsWith('/base-corretores')) {
        return true;
      }
    } catch {
      if (document.referrer.includes('/base-corretores')) {
        return true;
      }
    }
  }
  return false;
}

export function CorretorPage({ corretorId }: CorretorPageProps) {
  const { user, clearSession } = useAuth();
  const { location, navigate } = useRouter();
  const canManage = podeGerirCarteira(user?.papel);
  const fromBase = veioDaBase(location.state?.from);
  const backTo = fromBase ? '/base-corretores' : '/corretores';
  const backLabel = fromBase ? 'Voltar à base' : 'Voltar para a carteira';
  const shellSectionTitle = fromBase ? 'Base de Corretores' : 'Carteira';

  const [corretor, setCorretor] = useState<Corretor | null>(null);
  const [fichaBaseState, setFichaBaseState] = useState<{
    corretorId: string;
    data: FichaBase;
  } | null>(null);
  const [settledCorretorKey, setSettledCorretorKey] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const [activeTab, setActiveTab] = useState<ActiveTab>('dados');
  const [savingEtapa, setSavingEtapa] = useState(false);
  const [headerError, setHeaderError] = useState<string | null>(null);

  // Modal editar dados
  const [editOpen, setEditOpen] = useState(false);

  // Modal novo pedido de cadastro pela equipe (PJ com CNPJ, gestor/administrativo)
  const [novoPedidoOpen, setNovoPedidoOpen] = useState(false);

  // Modal trocar responsável (apenas administrativo/gestor)
  const [respModalOpen, setRespModalOpen] = useState(false);
  const [responsaveis, setResponsaveis] = useState<ResponsavelOut[]>([]);
  const [respLoading, setRespLoading] = useState(false);
  const [novoResponsavelId, setNovoResponsavelId] = useState('');
  const [respSubmitting, setRespSubmitting] = useState(false);
  const [respError, setRespError] = useState<string | null>(null);

  // Aba Interações
  const [interacoes, setInteracoes] = useState<Interacao[]>([]);
  const [interacoesTotal, setInteracoesTotal] = useState(0);
  const [interacoesPagina, setInteracoesPagina] = useState(1);
  const [interacoesSettledKey, setInteracoesSettledKey] = useState<string | null>(null);
  const [interacoesError, setInteracoesError] = useState<string | null>(null);
  const [interacaoTipo, setInteracaoTipo] = useState<TipoInteracao>('ligacao');
  const [interacaoEm, setInteracaoEm] = useState('');
  const [interacaoResumo, setInteracaoResumo] = useState('');
  const [interacaoFormError, setInteracaoFormError] = useState<string | null>(null);
  const [interacaoSubmitting, setInteracaoSubmitting] = useState(false);

  // Aba Bancário (carrega SOMENTE ao abrir a aba; gera auditoria na leitura)
  const [bancario, setBancario] = useState<DadosBancarios | null>(null);
  const [bancarioSettled, setBancarioSettled] = useState(false);
  const [bancarioError, setBancarioError] = useState<string | null>(null);
  const [bancarioSuccess, setBancarioSuccess] = useState<string | null>(null);
  const [bancarioForm, setBancarioForm] = useState<BancarioFormState>(emptyBancarioForm);
  const [bancarioSubmitting, setBancarioSubmitting] = useState(false);

  useDocumentTitle(corretor ? corretor.nome : 'Corretor');

  const corretorRequestKey = `${corretorId}:${reloadKey}`;
  const loading = settledCorretorKey !== corretorRequestKey;

  const interacoesRequestKey = corretor ? `${corretor.id}:${interacoesPagina}` : null;
  const interacoesLoading =
    activeTab === 'interacoes' &&
    interacoesRequestKey !== null &&
    interacoesSettledKey !== interacoesRequestKey;

  const bancarioLoading =
    activeTab === 'bancario' && canManage && Boolean(corretor) && !bancarioSettled;

  const etapaSelectId = useId();
  const tabDadosId = useId();
  const tabInteracoesId = useId();
  const tabBancarioId = useId();
  const panelDadosId = useId();
  const panelInteracoesId = useId();
  const panelBancarioId = useId();
  const respSelectId = useId();
  const interacaoTipoId = useId();
  const interacaoEmId = useId();
  const interacaoResumoId = useId();
  const bancoId = useId();
  const agenciaId = useId();
  const contaId = useId();
  const tipoContaId = useId();
  const pixId = useId();
  const titularRazaoId = useId();
  const titularCnpjId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  // Carrega dados do corretor
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getCorretor(corretorId, controller.signal)
      .then((data) => {
        if (!active) return;
        setCorretor(data);
        setNotFound(false);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') {
          return;
        }
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 404) {
            setNotFound(true);
            setCorretor(null);
            setPageError(null);
            return;
          }
        }
        setPageError('Não foi possível carregar os dados do corretor.');
      })
      .finally(() => {
        if (!active) return;
        setSettledCorretorKey(corretorRequestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [corretorId, corretorRequestKey, handleUnauthorized]);

  const loadedCorretorId = corretor?.id ?? null;
  const fichaBase =
    loadedCorretorId && fichaBaseState?.corretorId === loadedCorretorId
      ? fichaBaseState.data
      : null;

  // Carrega dados da ficha da base (situação nas seguradoras, contatos, visitas)
  useEffect(() => {
    if (!loadedCorretorId) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getFichaBaseCorretor(loadedCorretorId, controller.signal)
      .then((data) => {
        if (!active) return;
        setFichaBaseState({ corretorId: loadedCorretorId, data });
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
        // 404/403 ou erro na ficha da base: esconde as seções sem quebrar a página
        setFichaBaseState((prev) => (prev?.corretorId === loadedCorretorId ? null : prev));
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [loadedCorretorId, reloadKey, handleUnauthorized]);

  // Carrega interações quando a aba Interações está ativa
  useEffect(() => {
    if (
      activeTab !== 'interacoes' ||
      !corretor ||
      !interacoesRequestKey ||
      interacoesSettledKey === interacoesRequestKey
    ) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    listInteracoes(
      corretor.id,
      { pagina: interacoesPagina, porPagina: INTERACOES_POR_PAGINA },
      controller.signal,
    )
      .then((response) => {
        if (!active) return;
        setInteracoes(response.itens);
        setInteracoesTotal(response.total);
        setInteracoesError(null);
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
        setInteracoesError('Não foi possível carregar as interações.');
      })
      .finally(() => {
        if (!active) return;
        setInteracoesSettledKey(interacoesRequestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [
    activeTab,
    corretor,
    interacoesPagina,
    interacoesRequestKey,
    interacoesSettledKey,
    handleUnauthorized,
  ]);

  // Carrega dados bancários SOMENTE ao abrir a aba Bancário (e somente para administrativo/gestor)
  useEffect(() => {
    if (activeTab !== 'bancario' || !canManage || !corretor || bancarioSettled) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getDadosBancarios(corretor.id, controller.signal)
      .then((data) => {
        if (!active) return;
        setBancario(data);
        setBancarioForm(bancarioFormFromData(data));
        setBancarioError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') {
          return;
        }
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 403) {
            setBancarioError('Sem permissão para visualizar dados bancários.');
            return;
          }
        }
        setBancarioError('Não foi possível carregar os dados bancários.');
      })
      .finally(() => {
        if (!active) return;
        setBancarioSettled(true);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [activeTab, canManage, corretor, bancarioSettled, handleUnauthorized]);

  const isAnonimizado = corretor?.anonimizado_em !== null && corretor !== null;
  const podeCriarPedidoEquipe =
    canManage &&
    !isAnonimizado &&
    corretor?.tipo === 'pj' &&
    Boolean(corretor.documento?.trim());
  const podeEditar =
    !isAnonimizado &&
    Boolean(
      corretor &&
        (canManage || (user?.papel === 'comercial' && corretor.responsavel.id === user.id)),
    );

  const handleEtapaChange = async (novaEtapa: EtapaCorretor) => {
    if (!corretor || !podeEditar || novaEtapa === corretor.etapa) {
      return;
    }
    setHeaderError(null);
    setSavingEtapa(true);
    try {
      const updated = await editarCorretor(corretor.id, { etapa: novaEtapa });
      setCorretor(updated);
      setStatusMessage(`Etapa alterada para ${ETAPA_LABEL[novaEtapa]}.`);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409 || error.status === 422) {
          setHeaderError(
            error.detail ??
              (novaEtapa === 'ativo'
                ? 'SUSEP obrigatória para ativar o corretor.'
                : 'Não foi possível alterar a etapa do corretor.'),
          );
        } else {
          setHeaderError('Não foi possível alterar a etapa agora. Tente novamente.');
        }
      } else {
        setHeaderError('Não foi possível conectar ao servidor.');
      }
    } finally {
      setSavingEtapa(false);
    }
  };

  const openRespModal = async () => {
    if (!corretor || !canManage || isAnonimizado) {
      return;
    }
    setRespError(null);
    setNovoResponsavelId(corretor.responsavel.valido ? corretor.responsavel.id : '');
    setRespModalOpen(true);
    setRespLoading(true);
    try {
      const list = await listResponsaveis();
      setResponsaveis(list);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setRespError('Não foi possível carregar a lista de comerciais ativos.');
    } finally {
      setRespLoading(false);
    }
  };

  const handleTrocarResponsavel = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!corretor) return;
    if (!novoResponsavelId) {
      setRespError('Selecione o novo responsável comercial.');
      return;
    }
    setRespError(null);
    setRespSubmitting(true);
    try {
      const updated = await trocarResponsavel(corretor.id, novoResponsavelId);
      setCorretor(updated);
      setRespModalOpen(false);
      setStatusMessage(`Responsável alterado para ${updated.responsavel.nome}.`);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        setRespError(error.detail ?? 'Não foi possível trocar o responsável.');
      } else {
        setRespError('Não foi possível conectar ao servidor.');
      }
    } finally {
      setRespSubmitting(false);
    }
  };

  const handleRegistrarInteracao = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!corretor || isAnonimizado) return;

    const resumoTrimmed = interacaoResumo.trim();
    if (!resumoTrimmed) {
      setInteracaoFormError('Informe o resumo da interação.');
      return;
    }
    if (resumoTrimmed.length > MAX_RESUMO_LEN) {
      setInteracaoFormError(`O resumo deve ter no máximo ${MAX_RESUMO_LEN} caracteres.`);
      return;
    }

    let emIso: string | null = null;
    if (interacaoEm.trim()) {
      const parsed = new Date(interacaoEm);
      if (Number.isNaN(parsed.getTime())) {
        setInteracaoFormError('Informe uma data e hora válida.');
        return;
      }
      emIso = parsed.toISOString();
    }

    setInteracaoFormError(null);
    setInteracaoSubmitting(true);
    try {
      const created = await registrarInteracao(corretor.id, {
        tipo: interacaoTipo,
        em: emIso,
        resumo: resumoTrimmed,
      });
      setInteracaoResumo('');
      setInteracaoEm('');
      if (interacoesPagina === 1) {
        setInteracoes((prev) => [created, ...prev]);
        setInteracoesTotal((prev) => prev + 1);
      } else {
        setInteracoesPagina(1);
        setInteracoesSettledKey(null);
      }
      setStatusMessage('Interação registrada.');
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        setInteracaoFormError(error.detail ?? 'Não foi possível registrar a interação.');
      } else {
        setInteracaoFormError('Não foi possível conectar ao servidor.');
      }
    } finally {
      setInteracaoSubmitting(false);
    }
  };

  const handleSalvarBancario = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!corretor || !canManage || isAnonimizado) return;

    setBancarioError(null);
    setBancarioSuccess(null);

    const banco = optionalText(bancarioForm.banco);
    const agencia = optionalText(bancarioForm.agencia);
    const conta = optionalText(bancarioForm.conta);
    const tipoConta = bancarioForm.tipo_conta || null;
    const pix = optionalText(bancarioForm.pix);

    if (banco && !validarBancoCompe(banco)) {
      setBancarioError('Código do banco (COMPE) deve ter exatamente 3 dígitos.');
      return;
    }

    const algumCampoConta = Boolean(banco || agencia || conta || tipoConta);
    const contaCompleta = Boolean(banco && agencia && conta && tipoConta);

    if (algumCampoConta && !contaCompleta) {
      setBancarioError(
        'Preencha todos os campos da conta (banco, agência, conta e tipo) ou deixe-os em branco e informe apenas o Pix.',
      );
      return;
    }

    if (!contaCompleta && !pix) {
      setBancarioError('Informe a conta bancária completa ou uma chave Pix.');
      return;
    }

    const isCorretora = bancarioForm.titular_tipo === 'corretora';
    const titularRazao = optionalText(bancarioForm.titular_razao_social);
    const titularCnpjDigitos = soDigitos(bancarioForm.titular_cnpj);

    if (isCorretora) {
      if (!titularRazao) {
        setBancarioError('Informe a razão social da corretora titular.');
        return;
      }
      if (!titularCnpjDigitos || !validarCnpj(titularCnpjDigitos)) {
        setBancarioError('Informe um CNPJ válido para a corretora titular.');
        return;
      }
    }

    const payload: DadosBancariosIn = {
      banco,
      agencia,
      conta,
      tipo_conta: tipoConta,
      pix,
      titular_tipo: bancarioForm.titular_tipo,
      titular_razao_social: isCorretora ? titularRazao : null,
      titular_cnpj: isCorretora ? titularCnpjDigitos : null,
    };

    setBancarioSubmitting(true);
    try {
      const saved = await gravarDadosBancarios(corretor.id, payload);
      setBancario(saved);
      setBancarioForm(bancarioFormFromData(saved));
      setBancarioSuccess('Dados bancários salvos com sucesso.');
      setStatusMessage('Dados bancários salvos.');
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        setBancarioError(error.detail ?? 'Não foi possível salvar os dados bancários.');
      } else {
        setBancarioError('Não foi possível conectar ao servidor.');
      }
    } finally {
      setBancarioSubmitting(false);
    }
  };

  if (loading) {
    return (
      <AppShell sectionTitle={shellSectionTitle}>
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando corretor…</p>
        </div>
      </AppShell>
    );
  }

  if (notFound) {
    return (
      <AppShell sectionTitle={shellSectionTitle}>
        <section className="surface-card" aria-labelledby="corretor-nao-encontrado-heading">
          <h1 id="corretor-nao-encontrado-heading" className="page-title">
            Corretor não encontrado
          </h1>
          <p className="surface-card-desc">
            O corretor solicitado não existe ou não pertence à sua carteira.
          </p>
          <div>
            <Link to={backTo} className="btn btn-secondary">
              {IconArrowLeft}
              <span>{backLabel}</span>
            </Link>
          </div>
        </section>
      </AppShell>
    );
  }

  if (pageError || !corretor) {
    return (
      <AppShell sectionTitle={shellSectionTitle}>
        <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
          {IconAlert}
          <span style={{ flex: 1 }}>
            {pageError ?? 'Não foi possível carregar o corretor.'}
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadKey((prev) => prev + 1)}
          >
            Tentar novamente
          </button>
        </div>
        <Link to={backTo} className="btn btn-secondary">
          {IconArrowLeft}
          <span>{backLabel}</span>
        </Link>
      </AppShell>
    );
  }

  const interacoesTotalPaginas = Math.max(
    1,
    Math.ceil(interacoesTotal / INTERACOES_POR_PAGINA),
  );

  return (
    <AppShell sectionTitle={shellSectionTitle}>
      <Link
        to={backTo}
        className={fromBase ? 'btn btn-secondary btn-sm ficha-back-btn' : 'back-link'}
      >
        {IconArrowLeft}
        <span>{backLabel}</span>
      </Link>

      <div className="sr-only" role="status" aria-live="polite">
        {statusMessage}
      </div>

      {location.state?.aviso ? (
        <div className="alert alert-success" role="status" style={{ marginBottom: '16px' }}>
          <span>{location.state.aviso}</span>
        </div>
      ) : null}

      {isAnonimizado && corretor.anonimizado_em ? (
        <div className="alert alert-warn" role="status" style={{ marginBottom: '16px' }}>
          {IconWarning}
          <span>
            Este corretor foi anonimizado em {formatarDataHora(corretor.anonimizado_em)} e está
            em modo somente leitura.
          </span>
        </div>
      ) : null}

      <section className="detail-header-card" aria-labelledby="corretor-nome-heading">
        <div className="detail-header-top">
          <div className="detail-title-group">
            <div className="detail-title-row">
              <h1 id="corretor-nome-heading" className="page-title">
                {corretor.nome}
              </h1>
              <span className="badge badge-neutral">{corretor.tipo.toUpperCase()}</span>
              {isAnonimizado ? (
                <span className="badge badge-warn">Somente leitura</span>
              ) : null}
            </div>
            {corretor.nome_fantasia ? (
              <p className="page-desc">{corretor.nome_fantasia}</p>
            ) : null}
          </div>

          <div className="detail-meta-item">
            <label htmlFor={etapaSelectId} className="detail-meta-label">
              Etapa
            </label>
            {!podeEditar ? (
              <span className={ETAPA_BADGE_CLASS[corretor.etapa]}>
                <span className="badge-dot" aria-hidden="true" />
                <span>{ETAPA_LABEL[corretor.etapa]}</span>
              </span>
            ) : (
              <select
                id={etapaSelectId}
                aria-label="Etapa do corretor"
                className="select select-compact"
                value={corretor.etapa}
                disabled={savingEtapa}
                onChange={(event) =>
                  handleEtapaChange(event.target.value as EtapaCorretor)
                }
              >
                {ETAPAS_CORRETOR.map((etapa) => (
                  <option key={etapa} value={etapa}>
                    {ETAPA_LABEL[etapa]}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {headerError ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>{headerError}</span>
          </div>
        ) : null}

        <div className="detail-header-meta">
          <div className="detail-meta-group">
            <div className="detail-meta-item">
              <span className="detail-meta-label">Responsável:</span>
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

            {corretor.susep ? (
              <div className="detail-meta-item">
                <span className="detail-meta-label">SUSEP:</span>
                <span className="mono">{corretor.susep}</span>
              </div>
            ) : null}

            {corretor.fim_parceria_em ? (
              <div className="detail-meta-item">
                <span className="detail-meta-label">Fim da parceria:</span>
                <span>{formatarData(corretor.fim_parceria_em)}</span>
              </div>
            ) : null}
          </div>

          {podeEditar || (canManage && !isAnonimizado) ? (
            <div className="detail-header-actions">
              {podeCriarPedidoEquipe ? (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => setNovoPedidoOpen(true)}
                >
                  Novo pedido de cadastro
                </button>
              ) : null}
              {podeEditar ? (
                <Link
                  to={`/base-corretores/${corretor.id}/editar`}
                  state={{ from: fromBase ? '/base-corretores' : '/corretores' }}
                  className="btn btn-secondary btn-sm"
                >
                  {IconEdit}
                  <span>Editar</span>
                </Link>
              ) : null}
              {canManage && !isAnonimizado ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={openRespModal}
                >
                  Trocar responsável
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      <div
        className="tabs-list"
        role="tablist"
        aria-label="Seções do corretor"
        onKeyDown={(event) => {
          const tabs = Array.from(
            event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'),
          );
          const index = tabs.findIndex((tab) => tab === event.target);
          if (index < 0) return;
          let next: number;
          if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
          else if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
          else if (event.key === 'Home') next = 0;
          else if (event.key === 'End') next = tabs.length - 1;
          else return;
          event.preventDefault();
          tabs[next]?.focus();
          tabs[next]?.click();
        }}
      >
        <button
          id={tabDadosId}
          type="button"
          role="tab"
          className="tab-btn"
          aria-selected={activeTab === 'dados'}
          tabIndex={activeTab === 'dados' ? 0 : -1}
          aria-controls={panelDadosId}
          onClick={() => setActiveTab('dados')}
        >
          Dados
        </button>

        <button
          id={tabInteracoesId}
          type="button"
          role="tab"
          className="tab-btn"
          aria-selected={activeTab === 'interacoes'}
          tabIndex={activeTab === 'interacoes' ? 0 : -1}
          aria-controls={panelInteracoesId}
          onClick={() => setActiveTab('interacoes')}
        >
          Interações
        </button>

        {canManage ? (
          <button
            id={tabBancarioId}
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={activeTab === 'bancario'}
            tabIndex={activeTab === 'bancario' ? 0 : -1}
            aria-controls={panelBancarioId}
            onClick={() => setActiveTab('bancario')}
          >
            Bancário
          </button>
        ) : null}
      </div>

      {/* Aba: Dados */}
      {activeTab === 'dados' ? (
        <div
          id={panelDadosId}
          role="tabpanel"
          aria-labelledby={tabDadosId}
          className={fichaBase ? 'ficha-detail-grid' : 'detail-sections'}
        >
          <div className={fichaBase ? 'ficha-main-stack' : 'detail-sections'}>
            {fichaBase ? <FichaSeguradorasSection situacoes={fichaBase.situacoes} /> : null}

            <section className="surface-card">
              <div className="detail-card-head">
                <h2 className="surface-card-title">Identificação</h2>
                {podeEditar ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setEditOpen(true)}
                  >
                    {IconEdit}
                    <span>Editar dados</span>
                  </button>
                ) : null}
              </div>

              <dl className="detail-grid">
                <div className="detail-field">
                  <dt>Tipo</dt>
                  <dd>{TIPO_PESSOA_LABEL[corretor.tipo]}</dd>
                </div>
                <div className="detail-field">
                  <dt>{corretor.tipo === 'pj' ? 'Razão social' : 'Nome completo'}</dt>
                  <dd>{corretor.nome}</dd>
                </div>
                {corretor.tipo === 'pj' ? (
                  <div className="detail-field">
                    <dt>Nome fantasia</dt>
                    <dd>{corretor.nome_fantasia ?? '—'}</dd>
                  </div>
                ) : (
                  <div className="detail-field">
                    <dt>Data de nascimento</dt>
                    <dd>{corretor.nascimento ? formatarData(corretor.nascimento) : '—'}</dd>
                  </div>
                )}
                <div className="detail-field">
                  <dt>{corretor.tipo === 'pj' ? 'CNPJ' : 'CPF'}</dt>
                  <dd className="mono">
                    {corretor.documento
                      ? formatarDocumento(corretor.documento, corretor.tipo)
                      : '—'}
                  </dd>
                </div>
                <div className="detail-field">
                  <dt>SUSEP</dt>
                  <dd className="mono">{corretor.susep ?? '—'}</dd>
                </div>
              </dl>
            </section>

            <section className="surface-card">
              <h2 className="surface-card-title">Contato</h2>
              <dl className="detail-grid">
                <div className="detail-field">
                  <dt>E-mail</dt>
                  <dd>{corretor.email ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Telefone</dt>
                  <dd>{corretor.telefone ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>WhatsApp</dt>
                  <dd>{corretor.whatsapp ?? '—'}</dd>
                </div>
              </dl>
            </section>

            <section className="surface-card">
              <h2 className="surface-card-title">Endereço</h2>
              <dl className="detail-grid">
                <div className="detail-field">
                  <dt>CEP</dt>
                  <dd className="mono">{corretor.cep ? formatarCep(corretor.cep) : '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Logradouro</dt>
                  <dd>{corretor.logradouro ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Número</dt>
                  <dd>{corretor.numero ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Complemento</dt>
                  <dd>{corretor.complemento ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Bairro</dt>
                  <dd>{corretor.bairro ?? '—'}</dd>
                </div>
                <div className="detail-field">
                  <dt>Cidade / UF</dt>
                  <dd>
                    {corretor.cidade || corretor.uf
                      ? `${corretor.cidade ?? ''}${corretor.cidade && corretor.uf ? ' / ' : ''}${corretor.uf ?? ''}`
                      : '—'}
                  </dd>
                </div>
              </dl>
            </section>

            <section className="surface-card">
              <h2 className="surface-card-title">Registro</h2>
              <dl className="detail-grid">
                <div className="detail-field">
                  <dt>Criado em</dt>
                  <dd>{formatarDataHora(corretor.criado_em)}</dd>
                </div>
                <div className="detail-field">
                  <dt>Atualizado em</dt>
                  <dd>{formatarDataHora(corretor.atualizado_em)}</dd>
                </div>
                {corretor.fim_parceria_em ? (
                  <div className="detail-field">
                    <dt>Fim da parceria</dt>
                    <dd>{formatarData(corretor.fim_parceria_em)}</dd>
                  </div>
                ) : null}
                {corretor.anonimizado_em ? (
                  <div className="detail-field">
                    <dt>Anonimizado em</dt>
                    <dd>{formatarDataHora(corretor.anonimizado_em)}</dd>
                  </div>
                ) : null}
              </dl>
            </section>
          </div>

          {fichaBase ? (
            <aside className="ficha-side-stack" aria-label="Agenda de visitas e contatos">
              <FichaAgendaVisitasCard ficha={fichaBase} />
              <FichaContatosCard contatos={fichaBase.contatos} />
            </aside>
          ) : null}
        </div>
      ) : null}

      {/* Aba: Interações */}
      {activeTab === 'interacoes' ? (
        <div
          id={panelInteracoesId}
          role="tabpanel"
          aria-labelledby={tabInteracoesId}
          className="detail-sections"
        >
          {!isAnonimizado ? (
            <section className="surface-card" aria-labelledby="nova-interacao-heading">
              <h2 id="nova-interacao-heading" className="surface-card-title">
                Registrar interação
              </h2>

              <form className="form-stack" onSubmit={handleRegistrarInteracao} noValidate>
                {interacaoFormError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{interacaoFormError}</span>
                  </div>
                ) : null}

                <div className="form-grid-2">
                  <div className="field">
                    <label htmlFor={interacaoTipoId} className="field-label">
                      Tipo de contato
                    </label>
                    <select
                      id={interacaoTipoId}
                      className="select"
                      value={interacaoTipo}
                      onChange={(event) =>
                        setInteracaoTipo(event.target.value as TipoInteracao)
                      }
                      disabled={interacaoSubmitting}
                    >
                      {TIPOS_INTERACAO.map((tipo) => (
                        <option key={tipo} value={tipo}>
                          {TIPO_INTERACAO_LABEL[tipo]}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor={interacaoEmId} className="field-label">
                      Data e hora (opcional — padrão agora)
                    </label>
                    <input
                      id={interacaoEmId}
                      type="datetime-local"
                      className="input"
                      value={interacaoEm}
                      onChange={(event) => setInteracaoEm(event.target.value)}
                      disabled={interacaoSubmitting}
                    />
                  </div>
                </div>

                <div className="field">
                  <label htmlFor={interacaoResumoId} className="field-label">
                    Resumo
                  </label>
                  <textarea
                    id={interacaoResumoId}
                    className="textarea"
                    maxLength={MAX_RESUMO_LEN}
                    placeholder="Registre o que foi tratado com o corretor…"
                    value={interacaoResumo}
                    onChange={(event) => {
                      setInteracaoResumo(event.target.value);
                      if (interacaoFormError) setInteracaoFormError(null);
                    }}
                    disabled={interacaoSubmitting}
                    required
                  />
                  <span className="char-counter">
                    {interacaoResumo.length} / {MAX_RESUMO_LEN}
                  </span>
                </div>

                <div>
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={interacaoSubmitting}
                    aria-busy={interacaoSubmitting}
                  >
                    {interacaoSubmitting ? 'Registrando…' : 'Registrar interação'}
                  </button>
                </div>
              </form>
            </section>
          ) : null}

          <section className="surface-card" aria-labelledby="timeline-interacoes-heading">
            <h2 id="timeline-interacoes-heading" className="surface-card-title">
              Linha do tempo ({interacoesTotal})
            </h2>

            {interacoesError ? (
              <div className="alert alert-error" role="alert">
                {IconAlert}
                <span>{interacoesError}</span>
              </div>
            ) : null}

            {interacoesLoading ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando interações…</p>
              </div>
            ) : interacoes.length === 0 ? (
              <div className="empty-state">
                <p className="empty-desc">Nenhuma interação registrada ainda.</p>
              </div>
            ) : (
              <>
                <ol className="timeline">
                  {interacoes.map((item) => (
                    <li key={item.id} className="timeline-item">
                      <div className="timeline-head">
                        <span className="badge badge-neutral">
                          {TIPO_INTERACAO_LABEL[item.tipo]}
                        </span>
                        <div className="timeline-meta">
                          <span>{formatarDataHora(item.em)}</span>
                          <span aria-hidden="true">·</span>
                          <span>por {item.autor.nome}</span>
                        </div>
                      </div>
                      {item.resumo !== null ? (
                        <p className="timeline-body">{item.resumo}</p>
                      ) : (
                        <p className="timeline-body timeline-body-muted">
                          Resumo anonimizado
                        </p>
                      )}
                    </li>
                  ))}
                </ol>

                {interacoesTotal > INTERACOES_POR_PAGINA ? (
                  <div className="pagination-bar" style={{ marginTop: '12px' }}>
                    <span className="tabular">
                      Página {interacoesPagina} de {interacoesTotalPaginas}
                    </span>
                    <div className="pagination-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={interacoesPagina <= 1}
                        onClick={() => setInteracoesPagina((prev) => Math.max(1, prev - 1))}
                      >
                        Anterior
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={interacoesPagina >= interacoesTotalPaginas}
                        onClick={() =>
                          setInteracoesPagina((prev) =>
                            Math.min(interacoesTotalPaginas, prev + 1),
                          )
                        }
                      >
                        Próxima
                      </button>
                    </div>
                  </div>
                ) : null}
              </>
            )}
          </section>
        </div>
      ) : null}

      {/* Aba: Bancário (somente administrativo/gestor) */}
      {canManage && activeTab === 'bancario' ? (
        <div
          id={panelBancarioId}
          role="tabpanel"
          aria-labelledby={tabBancarioId}
          className="detail-sections"
        >
          <section className="surface-card" aria-labelledby="dados-bancarios-heading">
            <h2 id="dados-bancarios-heading" className="surface-card-title">
              Dados bancários para repasse
            </h2>

            {bancarioLoading ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando dados bancários…</p>
              </div>
            ) : (
              <>
                {bancario ? (
                  <div className="audit-meta">
                    <span>
                      Alterado em <strong>{formatarDataHora(bancario.atualizado_em)}</strong>{' '}
                      por <strong>{bancario.atualizado_por.nome}</strong>
                    </span>
                  </div>
                ) : (
                  <p className="surface-card-desc">
                    Nenhum dado bancário cadastrado para este corretor.
                  </p>
                )}

                {bancarioError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{bancarioError}</span>
                  </div>
                ) : null}

                {bancarioSuccess ? (
                  <div className="alert alert-success" role="status">
                    {IconCheck}
                    <span>{bancarioSuccess}</span>
                  </div>
                ) : null}

                {isAnonimizado ? (
                  bancario ? (
                    <dl className="detail-grid">
                      <div className="detail-field">
                        <dt>Titular</dt>
                        <dd>
                          {bancario.titular_tipo === 'corretora'
                            ? 'Corretora (PJ)'
                            : 'Próprio corretor'}
                        </dd>
                      </div>
                      <div className="detail-field">
                        <dt>Banco</dt>
                        <dd className="mono">{bancario.banco ?? '—'}</dd>
                      </div>
                      <div className="detail-field">
                        <dt>Agência / Conta</dt>
                        <dd className="mono">
                          {bancario.agencia || bancario.conta
                            ? `${bancario.agencia ?? ''} / ${bancario.conta ?? ''}`
                            : '—'}
                        </dd>
                      </div>
                      <div className="detail-field">
                        <dt>Pix</dt>
                        <dd>{bancario.pix ?? '—'}</dd>
                      </div>
                    </dl>
                  ) : null
                ) : (
                  <form className="form-stack" onSubmit={handleSalvarBancario} noValidate>
                    <div className="field">
                      <span className="field-label">Titular da conta</span>
                      <div className="radio-group" role="radiogroup" aria-label="Titular da conta">
                        <label className="radio-pill">
                          <input
                            type="radio"
                            name="titular_tipo"
                            value="corretor"
                            checked={bancarioForm.titular_tipo === 'corretor'}
                            onChange={() =>
                              setBancarioForm((prev) => ({
                                ...prev,
                                titular_tipo: 'corretor',
                              }))
                            }
                            disabled={bancarioSubmitting}
                          />
                          <span>Próprio corretor</span>
                        </label>
                        <label className="radio-pill">
                          <input
                            type="radio"
                            name="titular_tipo"
                            value="corretora"
                            checked={bancarioForm.titular_tipo === 'corretora'}
                            onChange={() =>
                              setBancarioForm((prev) => ({
                                ...prev,
                                titular_tipo: 'corretora',
                              }))
                            }
                            disabled={bancarioSubmitting}
                          />
                          <span>Corretora (PJ)</span>
                        </label>
                      </div>
                    </div>

                    {bancarioForm.titular_tipo === 'corretora' ? (
                      <div className="form-grid-2">
                        <div className="field">
                          <label htmlFor={titularRazaoId} className="field-label">
                            Razão social da corretora
                          </label>
                          <input
                            id={titularRazaoId}
                            type="text"
                            className="input"
                            maxLength={200}
                            value={bancarioForm.titular_razao_social}
                            onChange={(event) =>
                              setBancarioForm((prev) => ({
                                ...prev,
                                titular_razao_social: event.target.value,
                              }))
                            }
                            disabled={bancarioSubmitting}
                            required
                          />
                        </div>

                        <div className="field">
                          <label htmlFor={titularCnpjId} className="field-label">
                            CNPJ da corretora
                          </label>
                          <input
                            id={titularCnpjId}
                            type="text"
                            inputMode="numeric"
                            className="input mono"
                            placeholder="00.000.000/0000-00"
                            value={bancarioForm.titular_cnpj}
                            onChange={(event) =>
                              setBancarioForm((prev) => ({
                                ...prev,
                                titular_cnpj: formatarCnpj(event.target.value),
                              }))
                            }
                            disabled={bancarioSubmitting}
                            required
                          />
                        </div>
                      </div>
                    ) : null}

                    <div className="form-grid-2">
                      <div className="field">
                        <label htmlFor={bancoId} className="field-label">
                          Banco (código COMPE, 3 dígitos)
                        </label>
                        <input
                          id={bancoId}
                          type="text"
                          inputMode="numeric"
                          maxLength={3}
                          className="input mono"
                          placeholder="001"
                          value={bancarioForm.banco}
                          onChange={(event) =>
                            setBancarioForm((prev) => ({
                              ...prev,
                              banco: soDigitos(event.target.value).slice(0, 3),
                            }))
                          }
                          disabled={bancarioSubmitting}
                        />
                      </div>

                      <div className="field">
                        <label htmlFor={tipoContaId} className="field-label">
                          Tipo de conta
                        </label>
                        <select
                          id={tipoContaId}
                          className="select"
                          value={bancarioForm.tipo_conta}
                          onChange={(event) =>
                            setBancarioForm((prev) => ({
                              ...prev,
                              tipo_conta: event.target.value as TipoConta | '',
                            }))
                          }
                          disabled={bancarioSubmitting}
                        >
                          <option value="">Selecione</option>
                          {TIPOS_CONTA.map((tipo) => (
                            <option key={tipo} value={tipo}>
                              {TIPO_CONTA_LABEL[tipo]}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <div className="form-grid-2">
                      <div className="field">
                        <label htmlFor={agenciaId} className="field-label">
                          Agência
                        </label>
                        <input
                          id={agenciaId}
                          type="text"
                          className="input mono"
                          maxLength={40}
                          value={bancarioForm.agencia}
                          onChange={(event) =>
                            setBancarioForm((prev) => ({
                              ...prev,
                              agencia: event.target.value,
                            }))
                          }
                          disabled={bancarioSubmitting}
                        />
                      </div>

                      <div className="field">
                        <label htmlFor={contaId} className="field-label">
                          Conta
                        </label>
                        <input
                          id={contaId}
                          type="text"
                          className="input mono"
                          maxLength={40}
                          value={bancarioForm.conta}
                          onChange={(event) =>
                            setBancarioForm((prev) => ({
                              ...prev,
                              conta: event.target.value,
                            }))
                          }
                          disabled={bancarioSubmitting}
                        />
                      </div>
                    </div>

                    <div className="field">
                      <label htmlFor={pixId} className="field-label">
                        Chave Pix
                      </label>
                      <input
                        id={pixId}
                        type="text"
                        className="input"
                        maxLength={140}
                        placeholder="Chave Pix do titular"
                        value={bancarioForm.pix}
                        onChange={(event) =>
                          setBancarioForm((prev) => ({
                            ...prev,
                            pix: event.target.value,
                          }))
                        }
                        disabled={bancarioSubmitting}
                      />
                      <p className="field-hint">
                        Informe a conta bancária completa, a chave Pix, ou ambos.
                      </p>
                    </div>

                    <div>
                      <button
                        type="submit"
                        className="btn btn-primary"
                        disabled={bancarioSubmitting}
                        aria-busy={bancarioSubmitting}
                      >
                        {bancarioSubmitting ? 'Salvando…' : 'Salvar dados bancários'}
                      </button>
                    </div>
                  </form>
                )}
              </>
            )}
          </section>
        </div>
      ) : null}

      {/* Modal: Editar dados cadastrais */}
      <CorretorFormModal
        open={editOpen}
        mode="edit"
        initialCorretor={corretor}
        canChooseResponsavel={false}
        responsaveis={[]}
        onClose={() => setEditOpen(false)}
        onSuccess={(updated) => {
          setCorretor(updated);
          setEditOpen(false);
          setStatusMessage('Dados do corretor atualizados.');
        }}
        onUnauthorized={handleUnauthorized}
      />

      {/* Modal: Trocar responsável (somente administrativo/gestor) */}
      {canManage ? (
        <ModalDialog
          open={respModalOpen}
          title="Trocar responsável"
          description={`Escolha o comercial ativo que passará a atender ${corretor.nome}.`}
          onClose={() => setRespModalOpen(false)}
          footer={
            <>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setRespModalOpen(false)}
                disabled={respSubmitting}
              >
                Cancelar
              </button>
              <button
                type="submit"
                form="form-trocar-responsavel"
                className="btn btn-primary"
                disabled={respSubmitting || respLoading}
                aria-busy={respSubmitting}
              >
                {respSubmitting ? 'Salvando…' : 'Confirmar troca'}
              </button>
            </>
          }
        >
          <form
            id="form-trocar-responsavel"
            className="form-stack"
            onSubmit={handleTrocarResponsavel}
            noValidate
          >
            {respError ? (
              <div className="alert alert-error" role="alert">
                {IconAlert}
                <span>{respError}</span>
              </div>
            ) : null}

            <div className="field">
              <label htmlFor={respSelectId} className="field-label">
                Novo responsável comercial
              </label>
              <select
                id={respSelectId}
                className="select"
                value={novoResponsavelId}
                onChange={(event) => setNovoResponsavelId(event.target.value)}
                disabled={respLoading || respSubmitting}
                required
              >
                <option value="">
                  {respLoading ? 'Carregando comerciais…' : 'Selecione um comercial'}
                </option>
                {responsaveis.map((resp) => (
                  <option key={resp.id} value={resp.id}>
                    {resp.nome}
                  </option>
                ))}
              </select>
            </div>
          </form>
        </ModalDialog>
      ) : null}

      {podeCriarPedidoEquipe && novoPedidoOpen ? (
        <NovoPedidoEquipeDialog
          corretorId={corretor.id}
          onClose={() => setNovoPedidoOpen(false)}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
    </AppShell>
  );
}
