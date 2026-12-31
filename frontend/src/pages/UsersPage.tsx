import { erroSegundoFator } from '../auth/SegundoFator';
import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import { MotionConfig } from 'motion/react';
import {
  ApiError,
  apiFetch,
  atualizarUsuario,
  criarConvite,
  criarConviteCorretor,
  listCorretores,
  listUsuarios,
  redefinirAcesso,
  reemitirConvite,
} from '../api/client';
import { PORTAL_LIMITE_PILOTO_CORRETORES } from '../api/portal';
import {
  ESTADO_LABEL,
  ETAPA_LABEL,
  getEstadoUsuario,
  getIniciais,
  isPapelInterno,
  PAPEIS_INTERNOS,
  PAPEL_LABEL,
  type CorretorResumo,
  type EstadoUsuario,
  type LinkConviteResponse,
  type PapelInterno,
  type UsuarioItem,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { Decisoes, type ItemDecisao } from '../components/comum/Decisoes';
import { Numero } from '../components/comum/Numero';
import { Sanfona } from '../components/comum/Sanfona';
import { IconAlert, IconCheck, IconCopy, IconPlus, IconSearch } from '../components/Icons';
import { ModalDialog } from '../components/ModalDialog';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';
import './UsersPage.css';

type ConfirmAction =
  | { kind: 'reemitir'; user: UsuarioItem }
  | { kind: 'resetar-2fa'; user: UsuarioItem }
  | { kind: 'redefinir'; user: UsuarioItem }
  | { kind: 'toggle-ativo'; user: UsuarioItem };

type FiltroTipo = 'todos' | 'interno' | 'corretor';
type FiltroEstado = 'todos' | EstadoUsuario;

interface CreatedLinkState {
  recipientName: string;
  title: string;
  link: string;
  expiraEm: string;
}

const DATE_TIME_BR = new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short',
  timeStyle: 'short',
});

function formatExpiration(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return DATE_TIME_BR.format(date);
}

function normalizarDominio(valor: string | undefined): string | null {
  if (!valor) {
    return null;
  }
  const limpo = valor.trim().replace(/^@+/, '');
  return limpo.length > 0 ? limpo : null;
}

function mensagemDominioNaoPermitido(erro: ApiError): string | null {
  if (!erro.detail || !/dominio_nao_permitido/i.test(erro.detail)) {
    return null;
  }
  const dominioDoCampo = normalizarDominio(erro.dominio);
  if (dominioDoCampo) {
    return `Só e-mails @${dominioDoCampo} podem ser convidados para a equipe interna.`;
  }
  const resto = erro.detail.replace(/dominio_nao_permitido/i, '');
  const match = /@?([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+)/i.exec(
    resto,
  );
  if (match?.[1]) {
    return `Só e-mails @${match[1]} podem ser convidados para a equipe interna.`;
  }
  return 'Só e-mails do domínio interno permitido podem ser convidados para a equipe interna.';
}

// Conta histórica do legado (spec 021d): só a CLI cria; o backend recusa toda ação com 422.
export function isContaHistorica(usuario: UsuarioItem): boolean {
  return usuario.email.toLowerCase().endsWith('@legado.invalid');
}

const ESTADO_BADGE_CLASS: Record<EstadoUsuario, string> = {
  ativo: 'badge badge-success',
  pendente: 'badge badge-warn',
  inativo: 'badge badge-neutral',
};

function UsersSkeleton() {
  return (
    <div
      className="users-skeleton"
      role="status"
      aria-live="polite"
      aria-label="Carregando usuários…"
    >
      <span className="sr-only">Carregando usuários…</span>
      <div className="skeleton-block" style={{ height: '168px', borderRadius: '20px' }} />
      <div className="skeleton-block" style={{ height: '320px', borderRadius: '20px' }} />
    </div>
  );
}

export function UsersPage() {
  const { user: currentUser, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = currentUser?.papel === 'gestor';

  useDocumentTitle(isGestor ? 'Usuários' : 'Acesso restrito');

  const [users, setUsers] = useState<UsuarioItem[]>([]);
  const [loading, setLoading] = useState(isGestor);
  const [forbidden, setForbidden] = useState(!isGestor);
  const [pageError, setPageError] = useState<string | null>(null);
  const [erroDeCarga, setErroDeCarga] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [savingRoleId, setSavingRoleId] = useState<string | null>(null);
  const [sanfonaAberta, setSanfonaAberta] = useState<string | null>(null);

  // Filtros locais sobre a lista carregada
  const [busca, setBusca] = useState('');
  const [filtroTipo, setFiltroTipo] = useState<FiltroTipo>('todos');
  const [filtroEstado, setFiltroEstado] = useState<FiltroEstado>('todos');

  // Diálogo de convidar usuário interno
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteNome, setInviteNome] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [invitePapel, setInvitePapel] = useState<PapelInterno>('comercial');
  const [inviteNomeError, setInviteNomeError] = useState<string | null>(null);
  const [inviteEmailError, setInviteEmailError] = useState<string | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviteSubmitting, setInviteSubmitting] = useState(false);

  // Diálogo de convidar corretor externo (Portal do Corretor)
  const [brokerInviteOpen, setBrokerInviteOpen] = useState(false);
  const [corretoresOpcoes, setCorretoresOpcoes] = useState<CorretorResumo[]>([]);
  const [corretoresLoading, setCorretoresLoading] = useState(false);
  const [corretoresLoadError, setCorretoresLoadError] = useState<string | null>(null);
  const [brokerCorretorId, setBrokerCorretorId] = useState('');
  const [brokerNome, setBrokerNome] = useState('');
  const [brokerEmail, setBrokerEmail] = useState('');
  const [brokerCorretorError, setBrokerCorretorError] = useState<string | null>(null);
  const [brokerNomeError, setBrokerNomeError] = useState<string | null>(null);
  const [brokerEmailError, setBrokerEmailError] = useState<string | null>(null);
  const [brokerInviteError, setBrokerInviteError] = useState<string | null>(null);
  const [brokerSubmitting, setBrokerSubmitting] = useState(false);

  // Diálogo de confirmação (reemitir, redefinir, (des)ativar)
  const [confirmAction, setConfirmAction] = useState<ConfirmAction | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirmSubmitting, setConfirmSubmitting] = useState(false);

  // Estado do link gerado (compartilhado para exibir após convidar/reemitir/redefinir)
  const [createdLink, setCreatedLink] = useState<CreatedLinkState | null>(null);
  const [copied, setCopied] = useState(false);

  const inviteNomeId = useId();
  const inviteNomeErrorId = useId();
  const inviteEmailId = useId();
  const inviteEmailErrorId = useId();
  const invitePapelId = useId();
  const brokerCorretorIdInput = useId();
  const brokerCorretorErrorId = useId();
  const brokerNomeId = useId();
  const brokerNomeErrorId = useId();
  const brokerEmailId = useId();
  const brokerEmailErrorId = useId();
  const linkInputId = useId();

  const inviteNomeRef = useRef<HTMLInputElement | null>(null);
  const inviteEmailRef = useRef<HTMLInputElement | null>(null);
  const brokerCorretorRef = useRef<HTMLSelectElement | null>(null);
  const brokerNomeRef = useRef<HTMLInputElement | null>(null);
  const brokerEmailRef = useRef<HTMLInputElement | null>(null);
  const linkInputRef = useRef<HTMLInputElement | null>(null);
  const buscaRef = useRef<HTMLInputElement | null>(null);
  const [acionador, setAcionador] = useState<Element | null>(null);

  // O diálogo só devolve o foco se o acionador continuar na tela (o filtro pode tirar a linha).
  useEffect(() => {
    if (!confirmAction && acionador && !acionador.isConnected) {
      buscaRef.current?.focus();
    }
  }, [confirmAction, acionador]);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const reloadUsers = useCallback(
    async (options?: { ignoreUnauthorized?: boolean }) => {
      try {
        const list = await listUsuarios();
        setUsers(list);
        setForbidden(false);
        setPageError(null);
      } catch (error) {
        if (error instanceof ApiError) {
          if (error.status === 401) {
            if (!options?.ignoreUnauthorized) {
              handleUnauthorized();
            }
            return;
          }
          if (error.status === 403) {
            setForbidden(true);
            return;
          }
        }
        setErroDeCarga(true);
        setPageError('Não foi possível atualizar a lista de usuários.');
      }
    },
    [handleUnauthorized],
  );

  useEffect(() => {
    if (!isGestor) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    listUsuarios(controller.signal)
      .then((list) => {
        if (!active) return;
        setUsers(list);
        setForbidden(false);
        setPageError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 403) {
            setForbidden(true);
            return;
          }
        }
        setErroDeCarga(true);
        setPageError('Não foi possível carregar os usuários.');
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, handleUnauthorized]);

  const openInviteDialog = () => {
    setInviteNome('');
    setInviteEmail('');
    setInvitePapel('comercial');
    setInviteNomeError(null);
    setInviteEmailError(null);
    setInviteError(null);
    setCreatedLink(null);
    setCopied(false);
    setInviteOpen(true);
  };

  const closeInviteDialog = () => {
    if (inviteSubmitting) return;
    setInviteOpen(false);
    setCreatedLink(null);
    setCopied(false);
  };

  const loadCorretoresElegiveis = useCallback(async () => {
    setCorretoresLoading(true);
    setCorretoresLoadError(null);
    try {
      const pagina = await listCorretores({
        etapas: ['ativo', 'inativo'],
        porPagina: 100,
      });
      setCorretoresOpcoes(pagina.itens);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      setCorretoresLoadError('Não foi possível carregar os corretores da carteira.');
    } finally {
      setCorretoresLoading(false);
    }
  }, [handleUnauthorized]);

  const openBrokerInviteDialog = () => {
    setBrokerCorretorId('');
    setBrokerNome('');
    setBrokerEmail('');
    setBrokerCorretorError(null);
    setBrokerNomeError(null);
    setBrokerEmailError(null);
    setBrokerInviteError(null);
    setCreatedLink(null);
    setCopied(false);
    setBrokerInviteOpen(true);
    void loadCorretoresElegiveis();
  };

  const closeBrokerInviteDialog = () => {
    if (brokerSubmitting) return;
    setBrokerInviteOpen(false);
    setCreatedLink(null);
    setCopied(false);
  };

  const openConfirmDialog = (action: ConfirmAction) => {
    setAcionador(document.activeElement);
    setConfirmError(null);
    setCreatedLink(null);
    setCopied(false);
    setConfirmAction(action);
  };

  const closeConfirmDialog = () => {
    if (confirmSubmitting) return;
    const wasSelfReset =
      confirmAction?.kind === 'redefinir' &&
      confirmAction.user.id === currentUser?.id &&
      createdLink !== null;
    setConfirmAction(null);
    setConfirmError(null);
    setCreatedLink(null);
    setCopied(false);
    if (wasSelfReset) {
      handleUnauthorized();
    }
  };

  const handleCopyLink = async (link: string) => {
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(link);
      } else if (linkInputRef.current) {
        linkInputRef.current.select();
        document.execCommand('copy');
      }
      setCopied(true);
      setStatusMessage('Link de convite copiado para a área de transferência.');
    } catch {
      linkInputRef.current?.select();
      setStatusMessage('Selecione e copie o link manualmente.');
    }
  };

  const handleCreateInvite = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (inviteSubmitting) return;
    setInviteError(null);

    const trimmedNome = inviteNome.trim();
    const trimmedEmail = inviteEmail.trim();
    let nextNomeError: string | null = null;
    let nextEmailError: string | null = null;

    if (!trimmedNome) {
      nextNomeError = 'Informe o nome do usuário.';
    }
    if (!trimmedEmail) {
      nextEmailError = 'Informe o e-mail do usuário.';
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      nextEmailError = 'Informe um endereço de e-mail válido.';
    }

    setInviteNomeError(nextNomeError);
    setInviteEmailError(nextEmailError);

    if (nextNomeError) {
      inviteNomeRef.current?.focus();
      return;
    }
    if (nextEmailError) {
      inviteEmailRef.current?.focus();
      return;
    }

    setInviteSubmitting(true);
    try {
      const response = await criarConvite({
        nome: trimmedNome,
        email: trimmedEmail,
        papel: invitePapel,
      });
      setCreatedLink({
        recipientName: trimmedNome,
        title: 'Convite criado',
        link: response.link,
        expiraEm: response.expira_em,
      });
      setStatusMessage(`Convite criado para ${trimmedNome}.`);
      await reloadUsers();
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409) {
          setInviteError('Já existe um usuário cadastrado com este e-mail.');
        } else if (error.status === 422) {
          setInviteError(
            mensagemDominioNaoPermitido(error) ??
              'Verifique os dados informados (nome, e-mail ou papel inválido).',
          );
        } else {
          setInviteError('Não foi possível criar o convite agora. Tente novamente.');
        }
      } else {
        setInviteError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setInviteSubmitting(false);
    }
  };

  const handleCreateBrokerInvite = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (brokerSubmitting) return;
    setBrokerInviteError(null);

    const trimmedNome = brokerNome.trim();
    const trimmedEmail = brokerEmail.trim();
    let nextCorretorError: string | null = null;
    let nextNomeError: string | null = null;
    let nextEmailError: string | null = null;

    if (!brokerCorretorId) {
      nextCorretorError = 'Selecione o corretor da carteira.';
    }
    if (!trimmedNome) {
      nextNomeError = 'Informe o nome do usuário do corretor.';
    }
    if (!trimmedEmail) {
      nextEmailError = 'Informe o e-mail de acesso.';
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      nextEmailError = 'Informe um endereço de e-mail válido.';
    }

    setBrokerCorretorError(nextCorretorError);
    setBrokerNomeError(nextNomeError);
    setBrokerEmailError(nextEmailError);

    if (nextCorretorError) {
      brokerCorretorRef.current?.focus();
      return;
    }
    if (nextNomeError) {
      brokerNomeRef.current?.focus();
      return;
    }
    if (nextEmailError) {
      brokerEmailRef.current?.focus();
      return;
    }

    setBrokerSubmitting(true);
    try {
      const response = await criarConviteCorretor({
        nome: trimmedNome,
        email: trimmedEmail,
        corretor_id: brokerCorretorId,
      });
      setCreatedLink({
        recipientName: trimmedNome,
        title: 'Convite de corretor criado',
        link: response.link,
        expiraEm: response.expira_em,
      });
      setStatusMessage(`Convite de corretor criado para ${trimmedNome}.`);
      await reloadUsers();
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409) {
          setBrokerInviteError('Este e-mail não está disponível para convite.');
        } else if (error.status === 404) {
          setBrokerInviteError('Corretor não encontrado ou sem permissão para convite.');
        } else if (error.status === 422) {
          const detail = error.detail ?? '';
          if (!detail || /limite|piloto|2fa/i.test(detail)) {
            setBrokerInviteError(
              `Limite do piloto atingido: o portal permite no máximo ${PORTAL_LIMITE_PILOTO_CORRETORES} corretores ativos antes da ativação do 2FA.`,
            );
          } else {
            setBrokerInviteError(detail);
          }
        } else {
          setBrokerInviteError('Não foi possível criar o convite do corretor agora. Tente novamente.');
        }
      } else {
        setBrokerInviteError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setBrokerSubmitting(false);
    }
  };

  const handleRoleChange = async (target: UsuarioItem, novoPapel: PapelInterno) => {
    if (savingRoleId !== null || novoPapel === target.papel) {
      return;
    }
    setPageError(null);
    setErroDeCarga(false);
    setSavingRoleId(target.id);
    try {
      await atualizarUsuario(target.id, { papel: novoPapel });
      setUsers((prev) =>
        prev.map((item) => (item.id === target.id ? { ...item, papel: novoPapel } : item)),
      );
      setStatusMessage(
        `Papel de ${target.nome} alterado para ${PAPEL_LABEL[novoPapel]}.`,
      );
      if (target.id === currentUser?.id) {
        // Mudança de papel revoga sessões do próprio usuário.
        handleUnauthorized();
      }
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409) {
          setPageError(
            error.detail ??
              'Não é possível alterar o papel do último gestor ativo da corretora.',
          );
        } else if (error.status === 422) {
          setPageError('Papel inválido para usuário interno.');
        } else {
          setPageError('Não foi possível alterar o papel do usuário.');
        }
      } else {
        setPageError('Não foi possível conectar ao servidor.');
      }
    } finally {
      setSavingRoleId(null);
    }
  };

  const resetar2fa = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (confirmSubmitting || confirmAction?.kind !== 'resetar-2fa') return;
    const form = event.currentTarget;
    const dados = new FormData(form);
    setConfirmError(null);
    setConfirmSubmitting(true);
    try {
      const response = await apiFetch(`/usuarios/${encodeURIComponent(confirmAction.user.id)}/2fa/resetar`, {
        method: 'POST',
        body: { senha: dados.get('senha'), codigo_totp: dados.get('codigo') },
      });
      const resultado: LinkConviteResponse = await response.json();
      setCreatedLink({
        recipientName: confirmAction.user.nome,
        title: '2FA redefinido',
        link: resultado.link,
        expiraEm: resultado.expira_em,
      });
      await reloadUsers();
    } catch (error) {
      setConfirmError(erroSegundoFator(error));
    } finally {
      form.reset();
      setConfirmSubmitting(false);
    }
  };

  const handleConfirmSubmit = async () => {
    if (!confirmAction || confirmSubmitting) {
      return;
    }
    setConfirmError(null);
    setConfirmSubmitting(true);

    try {
      if (confirmAction.kind === 'reemitir') {
        const res: LinkConviteResponse = await reemitirConvite(confirmAction.user.id);
        setCreatedLink({
          recipientName: confirmAction.user.nome,
          title: 'Novo link de convite',
          link: res.link,
          expiraEm: res.expira_em,
        });
        setStatusMessage(`Convite reemitido para ${confirmAction.user.nome}.`);
        await reloadUsers();
        return;
      }

      if (confirmAction.kind === 'redefinir') {
        const res: LinkConviteResponse = await redefinirAcesso(confirmAction.user.id);
        setCreatedLink({
          recipientName: confirmAction.user.nome,
          title: 'Acesso redefinido',
          link: res.link,
          expiraEm: res.expira_em,
        });
        setStatusMessage(`Acesso redefinido para ${confirmAction.user.nome}.`);
        await reloadUsers({
          ignoreUnauthorized: confirmAction.user.id === currentUser?.id,
        });
        return;
      }

      const nextAtivo = !confirmAction.user.ativo;
      await atualizarUsuario(confirmAction.user.id, { ativo: nextAtivo });
      setUsers((prev) =>
        prev.map((item) =>
          item.id === confirmAction.user.id ? { ...item, ativo: nextAtivo } : item,
        ),
      );
      setStatusMessage(
        nextAtivo
          ? `Usuário ${confirmAction.user.nome} reativado.`
          : `Usuário ${confirmAction.user.nome} desativado.`,
      );
      setConfirmAction(null);
      if (!nextAtivo && confirmAction.user.id === currentUser?.id) {
        handleUnauthorized();
      }
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409) {
          if (confirmAction.kind === 'reemitir') {
            setConfirmError(
              error.detail ?? 'Só é possível reemitir convite para usuários pendentes.',
            );
          } else if (confirmAction.kind === 'redefinir') {
            setConfirmError(
              error.detail ??
                'Não é possível redefinir acesso de usuário inativo ou do último gestor ativo.',
            );
          } else {
            setConfirmError(
              error.detail ?? 'Não é possível desativar o último gestor ativo.',
            );
          }
        } else if (error.status === 422 && confirmAction.kind === 'reemitir') {
          setConfirmError(
            mensagemDominioNaoPermitido(error) ??
              'Não foi possível concluir a operação. Tente novamente.',
          );
        } else {
          setConfirmError('Não foi possível concluir a operação. Tente novamente.');
        }
      } else {
        setConfirmError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setConfirmSubmitting(false);
    }
  };

  const usuariosFiltrados = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return users.filter((u) => {
      if (filtroTipo === 'interno' && !isPapelInterno(u.papel)) return false;
      if (filtroTipo === 'corretor' && isPapelInterno(u.papel)) return false;
      if (filtroEstado !== 'todos' && getEstadoUsuario(u) !== filtroEstado) return false;
      if (termo) {
        const alvo = `${u.nome} ${u.email} ${u.corretor_nome ?? ''}`.toLowerCase();
        if (!alvo.includes(termo)) return false;
      }
      return true;
    });
  }, [users, busca, filtroTipo, filtroEstado]);

  if (forbidden) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card" aria-labelledby="acesso-restrito-heading">
          <h1 id="acesso-restrito-heading" className="page-title">
            Acesso restrito
          </h1>
          <p className="surface-card-desc">
            A gestão de usuários é exclusiva para perfis de gestor da Schmid Corretora.
          </p>
          <div>
            <Link to="/" className="btn btn-secondary">
              Voltar ao início
            </Link>
          </div>
        </section>
      </AppShell>
    );
  }

  let totalAtivos = 0;
  let totalPendentes = 0;
  let totalInativos = 0;
  let totalCorretoresAtivos = 0;
  const usuariosPendentes: UsuarioItem[] = [];

  for (const u of users) {
    const estado = getEstadoUsuario(u);
    if (estado === 'ativo') totalAtivos += 1;
    else if (estado === 'pendente') totalPendentes += 1;
    else totalInativos += 1;

    if (u.papel === 'corretor' && u.ativo) {
      totalCorretoresAtivos += 1;
    }
    if (estado === 'pendente' && !isContaHistorica(u)) {
      usuariosPendentes.push(u);
    }
  }

  const itensDecisao: ItemDecisao[] = usuariosPendentes.map((u) => ({
    id: `pendente-${u.id}`,
    titulo: `Convite pendente · ${u.nome}`,
    texto: `${u.email} ainda não ativou o acesso. Você pode reemitir um novo link (válido por 72 h).`,
    acoes: (
      <button
        type="button"
        className="btn btn-primary"
        aria-label={`Reemitir convite para ${u.nome}`}
        onClick={() => openConfirmDialog({ kind: 'reemitir', user: u })}
      >
        Reemitir para {u.nome}
      </button>
    ),
  }));

  if (totalCorretoresAtivos >= PORTAL_LIMITE_PILOTO_CORRETORES) {
    itensDecisao.push({
      id: 'limite-piloto',
      titulo: `Limite do piloto atingido (${totalCorretoresAtivos} de ${PORTAL_LIMITE_PILOTO_CORRETORES})`,
      texto:
        'Para convidar um novo corretor antes da ativação do 2FA, desative primeiro um acesso existente do portal.',
      acoes: (
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => setFiltroTipo('corretor')}
        >
          Ver corretores
        </button>
      ),
    });
  }

  const tituloDecisoes =
    itensDecisao.length === 0
      ? 'Tudo em dia'
      : itensDecisao.length === 1
        ? '1 ponto para acompanhar'
        : `${itensDecisao.length} pontos para acompanhar`;

  const temFiltroAtivo = busca.trim() !== '' || filtroTipo !== 'todos' || filtroEstado !== 'todos';

  const confirmMeta = confirmAction
    ? confirmAction.kind === 'resetar-2fa'
      ? {
          title: 'Redefinir 2FA',
          description: `Verifique a identidade de ${confirmAction.user.nome} pelo canal já conhecido e entregue o novo link pelo mesmo canal.`,
          confirmLabel: confirmSubmitting ? 'Redefinindo…' : 'Redefinir 2FA',
          danger: true,
        }
      : confirmAction.kind === 'reemitir'
        ? {
            title: 'Reemitir convite',
            description: `Um novo link será gerado para ${confirmAction.user.nome} e o link anterior deixará de funcionar.`,
            confirmLabel: confirmSubmitting ? 'Reemitindo…' : 'Confirmar reemissão',
            danger: false,
          }
        : confirmAction.kind === 'redefinir'
          ? {
              title: 'Redefinir acesso',
              description: `A senha de ${confirmAction.user.nome} será apagada, todas as sessões abertas serão encerradas e um novo link de convite será gerado.`,
              confirmLabel: confirmSubmitting ? 'Redefinindo…' : 'Confirmar redefinição',
              danger: true,
            }
          : confirmAction.user.ativo
            ? {
                title: 'Desativar usuário',
                description: `Desativar ${confirmAction.user.nome} encerrará imediatamente todas as sessões abertas e bloqueará novos acessos.`,
                confirmLabel: confirmSubmitting ? 'Desativando…' : 'Confirmar desativação',
                danger: true,
              }
            : {
                title: 'Reativar usuário',
                description: `Reativar ${confirmAction.user.nome} permitirá que o usuário volte a acessar o CRM.`,
                confirmLabel: confirmSubmitting ? 'Reativando…' : 'Confirmar reativação',
                danger: false,
              }
    : null;

  return (
    <AppShell sectionTitle="Usuários" wide>
      <MotionConfig reducedMotion="user">
        <div className="users-pagina">
          <div className="page-header">
            <div>
              <h1 className="page-title">Usuários</h1>
              <p className="page-desc">
                Gerencie convites, papéis da equipe interna e acessos externos do Portal do
                Corretor.
              </p>
            </div>

            <div className="row-actions">
              <button type="button" className="btn btn-secondary" onClick={openBrokerInviteDialog}>
                {IconPlus}
                <span>Convidar corretor</span>
              </button>
              <button type="button" className="btn btn-primary" onClick={openInviteDialog}>
                {IconPlus}
                <span>Convidar usuário</span>
              </button>
            </div>
          </div>

          <div className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </div>

          {pageError ? (
            <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
              {IconAlert}
              <span style={{ flex: 1 }}>{pageError}</span>
              {erroDeCarga ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => void reloadUsers()}
                >
                  Tentar novamente
                </button>
              ) : null}
            </div>
          ) : null}

          {loading ? (
            <UsersSkeleton />
          ) : users.length === 0 && pageError ? null : users.length === 0 ? (
            <div className="users-tabela-caixa">
              <div className="empty-state">
                <h2 className="empty-title">Nenhum usuário encontrado</h2>
                <p className="empty-desc">
                  Convide integrantes da equipe para liberar o acesso ao CRM.
                </p>
                <div className="row-actions">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={openBrokerInviteDialog}
                  >
                    {IconPlus}
                    <span>Convidar corretor</span>
                  </button>
                  <button type="button" className="btn btn-primary" onClick={openInviteDialog}>
                    {IconPlus}
                    <span>Convidar usuário</span>
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              <div className="users-topo">
                <section className="users-quadro" aria-label="Resumo de usuários">
                  <div className="users-quadro-topo">
                    <div className="users-numero-bloco">
                      <span className="users-numero-rotulo">Usuários ativos</span>
                      <div className="users-numero-valor">
                        <Numero texto={String(totalAtivos)} />
                      </div>
                      <p className="users-numero-meta">
                        de {users.length} {users.length === 1 ? 'cadastrado' : 'cadastrados'}
                      </p>
                    </div>
                  </div>

                  <div className="users-barra-prop" aria-hidden="true">
                    {totalAtivos > 0 ? (
                      <span className="users-barra-seg ok" style={{ flex: totalAtivos }} />
                    ) : null}
                    {totalPendentes > 0 ? (
                      <span className="users-barra-seg espera" style={{ flex: totalPendentes }} />
                    ) : null}
                    {totalInativos > 0 ? (
                      <span className="users-barra-seg ruim" style={{ flex: totalInativos }} />
                    ) : null}
                  </div>

                  <dl className="users-fatos">
                    <div className="users-fato">
                      <dt>
                        <span className="users-ponto-cor espera" aria-hidden="true" />
                        Pendentes
                      </dt>
                      <dd>{totalPendentes}</dd>
                    </div>
                    <div className="users-fato">
                      <dt>
                        <span className="users-ponto-cor ruim" aria-hidden="true" />
                        Inativos
                      </dt>
                      <dd>{totalInativos}</dd>
                    </div>
                    <div className="users-fato">
                      <dt>Portal (piloto)</dt>
                      <dd
                        className={
                          totalCorretoresAtivos >= PORTAL_LIMITE_PILOTO_CORRETORES
                            ? 'alerta'
                            : undefined
                        }
                      >
                        {totalCorretoresAtivos} / {PORTAL_LIMITE_PILOTO_CORRETORES}
                      </dd>
                    </div>
                  </dl>
                </section>

                <Decisoes
                  rotulo="Pendências de acesso"
                  titulo={tituloDecisoes}
                  vazio="Nenhum convite pendente de ativação."
                  itens={itensDecisao}
                />
              </div>

              <section className="users-filtros" aria-label="Filtrar usuários">
                <div className="users-busca">
                  <span className="users-busca-icone" aria-hidden="true">
                    {IconSearch}
                  </span>
                  <input
                    ref={buscaRef}
                    type="search"
                    className="input"
                    aria-label="Buscar usuário"
                    placeholder="Buscar por nome, e-mail ou corretor…"
                    value={busca}
                    onChange={(event) => setBusca(event.target.value)}
                  />
                </div>

                <div className="users-chips" role="group" aria-label="Tipo de acesso">
                  {(
                    [
                      ['todos', 'Todos'],
                      ['interno', 'Equipe interna'],
                      ['corretor', 'Portal do corretor'],
                    ] as const
                  ).map(([id, rotulo]) => (
                    <button
                      key={id}
                      type="button"
                      className="users-chip"
                      aria-pressed={filtroTipo === id}
                      onClick={() => setFiltroTipo(id)}
                    >
                      {rotulo}
                    </button>
                  ))}
                </div>

                <select
                  aria-label="Filtrar por estado"
                  className="select users-filtro-select"
                  value={filtroEstado}
                  onChange={(event) => setFiltroEstado(event.target.value as FiltroEstado)}
                >
                  <option value="todos">Todos os estados</option>
                  <option value="ativo">Ativos</option>
                  <option value="pendente">Pendentes</option>
                  <option value="inativo">Inativos</option>
                </select>

                <span className="users-contagem">
                  {usuariosFiltrados.length} de {users.length}
                </span>

                {temFiltroAtivo ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      setBusca('');
                      setFiltroTipo('todos');
                      setFiltroEstado('todos');
                    }}
                  >
                    Limpar filtros
                  </button>
                ) : null}
              </section>

              <div className="users-tabela-caixa">
                {usuariosFiltrados.length === 0 ? (
                  <div className="empty-state">
                    <h2 className="empty-title">Nenhum usuário com este filtro</h2>
                    <p className="empty-desc">
                      {users.length === 1
                        ? 'Há 1 usuário cadastrado. Limpe os filtros para vê-lo.'
                        : `Há ${users.length} usuários cadastrados. Limpe os filtros para ver todos.`}
                    </p>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => {
                        setBusca('');
                        setFiltroTipo('todos');
                        setFiltroEstado('todos');
                      }}
                    >
                      Limpar filtros
                    </button>
                  </div>
                ) : (
                  <div className="table-scroll">
                    <table role="table" className="data-table tabela-bloco-movel">
                      <caption className="sr-only">
                        Usuários internos da Schmid Corretora
                      </caption>
                      <thead role="rowgroup">
                        <tr role="row">
                          <th role="columnheader" scope="col">
                            Nome
                          </th>
                          <th role="columnheader" scope="col">
                            E-mail
                          </th>
                          <th role="columnheader" scope="col">
                            Papel
                          </th>
                          <th role="columnheader" scope="col">
                            Corretor vinculado
                          </th>
                          <th role="columnheader" scope="col">
                            Estado
                          </th>
                          <th role="columnheader" scope="col">
                            Ações
                          </th>
                        </tr>
                      </thead>
                      <tbody role="rowgroup">
                        {usuariosFiltrados.map((usuario) => {
                          const estado = getEstadoUsuario(usuario);
                          const isSelf = usuario.id === currentUser?.id;
                          const isCorretorExterno = !isPapelInterno(usuario.papel);
                          const historica = isContaHistorica(usuario);

                          return (
                            <tr role="row" key={usuario.id}>
                              <td role="cell" className="users-cel-nome" data-rotulo="Nome">
                                <div className="user-row-name">
                                  <span className="user-avatar" aria-hidden="true">
                                    {getIniciais(usuario.nome)}
                                  </span>
                                  <span className="user-row-title">
                                    {usuario.nome}
                                    {isSelf ? (
                                      <span className="user-self-tag">(você)</span>
                                    ) : null}
                                  </span>
                                </div>
                              </td>
                              <td role="cell" className="mono users-email-cel" data-rotulo="E-mail">
                                {usuario.email}
                              </td>
                              <td role="cell" data-rotulo="Papel">
                                {isCorretorExterno || historica ? (
                                  <span className="badge badge-neutral">
                                    {PAPEL_LABEL[usuario.papel]}
                                  </span>
                                ) : (
                                  <select
                                    aria-label={`Papel de ${usuario.nome}`}
                                    className="select select-compact"
                                    value={usuario.papel}
                                    disabled={savingRoleId !== null}
                                    onChange={(event) =>
                                      handleRoleChange(usuario, event.target.value as PapelInterno)
                                    }
                                  >
                                    {PAPEIS_INTERNOS.map((papel) => (
                                      <option key={papel} value={papel}>
                                        {PAPEL_LABEL[papel]}
                                      </option>
                                    ))}
                                  </select>
                                )}
                              </td>
                              <td
                                role="cell"
                                className="users-cel-larga"
                                data-rotulo="Corretor vinculado"
                              >
                                {usuario.corretor_nome ? usuario.corretor_nome : '—'}
                              </td>
                              <td role="cell" className="users-cel-estado" data-rotulo="Estado">
                                <div className="users-estado-cel">
                                  <span className={ESTADO_BADGE_CLASS[estado]}>
                                    <span className="badge-dot" aria-hidden="true" />
                                    <span>{ESTADO_LABEL[estado]}</span>
                                  </span>
                                  {historica ? (
                                    <span className="badge badge-neutral">Histórica (legado)</span>
                                  ) : null}
                                </div>
                              </td>
                              <td role="cell" className="bloco-acoes users-acoes-cel">
                                {historica ? (
                                  <span className="users-sem-acoes">Sem ações</span>
                                ) : (
                                  <div className="row-actions">
                                    {estado === 'pendente' ? (
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        onClick={() =>
                                          openConfirmDialog({ kind: 'reemitir', user: usuario })
                                        }
                                      >
                                        Reemitir convite
                                      </button>
                                    ) : null}

                                    {estado === 'ativo' &&
                                    currentUser?.mfa_ativo &&
                                    usuario.id !== currentUser.id ? (
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        onClick={() =>
                                          openConfirmDialog({ kind: 'resetar-2fa', user: usuario })
                                        }
                                      >
                                        Redefinir 2FA
                                      </button>
                                    ) : null}

                                    {estado === 'ativo' ? (
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        onClick={() =>
                                          openConfirmDialog({ kind: 'redefinir', user: usuario })
                                        }
                                      >
                                        Redefinir acesso
                                      </button>
                                    ) : null}

                                    <button
                                      type="button"
                                      className={
                                        usuario.ativo
                                          ? 'btn btn-danger-outline btn-sm'
                                          : 'btn btn-secondary btn-sm'
                                      }
                                      onClick={() =>
                                        openConfirmDialog({ kind: 'toggle-ativo', user: usuario })
                                      }
                                    >
                                      {usuario.ativo ? 'Desativar' : 'Reativar'}
                                    </button>
                                  </div>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}

          <Sanfona
            aberto={sanfonaAberta}
            onAbrir={setSanfonaAberta}
            itens={[
              {
                id: 'regras-usuarios',
                estado: 'fora',
                titulo: 'Papéis, convites e segurança de acesso',
                conteudo: (
                  <ul className="users-regras">
                    <li>
                      <strong>Gestor:</strong> acesso completo, incluindo Painel, Auditoria e gestão
                      de Usuários. O CRM impede alterar ou desativar o último gestor ativo.
                    </li>
                    <li>
                      <strong>Administrativo</strong> e <strong>Comercial:</strong> acesso às áreas
                      operacionais internas conforme o papel; não acessam Auditoria nem Usuários.
                    </li>
                    <li>
                      <strong>Corretor:</strong> acesso externo restrito ao Portal do Corretor,
                      vinculado a uma única corretora. Limite de {PORTAL_LIMITE_PILOTO_CORRETORES}{' '}
                      ativos no piloto antes do 2FA.
                    </li>
                    <li>
                      Links de convite e redefinição valem por 72 horas e são exibidos uma única vez
                      para envio manual pelo gestor.
                    </li>
                  </ul>
                ),
              },
            ]}
          />

          {/* Diálogo: Convidar usuário */}
          <ModalDialog
            open={inviteOpen}
            title={createdLink ? createdLink.title : 'Convidar usuário'}
            description={
              createdLink
                ? `Compartilhe o link abaixo com ${createdLink.recipientName}. Ele expira em ${formatExpiration(createdLink.expiraEm)}.`
                : 'Informe nome, e-mail e papel para gerar um link de ativação válido por 72 horas.'
            }
            onClose={closeInviteDialog}
            footer={
              createdLink ? (
                <button type="button" className="btn btn-primary" onClick={closeInviteDialog}>
                  Concluir
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={closeInviteDialog}
                    disabled={inviteSubmitting}
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    form="form-convidar-usuario"
                    className="btn btn-primary"
                    disabled={inviteSubmitting}
                    aria-busy={inviteSubmitting}
                  >
                    {inviteSubmitting ? 'Gerando convite…' : 'Gerar convite'}
                  </button>
                </>
              )
            }
          >
            {createdLink ? (
              <>
                <div className="alert alert-success" role="status">
                  {IconCheck}
                  <span>
                    Link gerado com sucesso. Por segurança, ele não é enviado por e-mail e só é
                    exibido agora.
                  </span>
                </div>
                <div className="field">
                  <label htmlFor={linkInputId} className="field-label">
                    Link do convite
                  </label>
                  <div className="invite-link-box">
                    <input
                      ref={linkInputRef}
                      id={linkInputId}
                      type="text"
                      className="input"
                      value={createdLink.link}
                      readOnly
                      onFocus={(event) => event.currentTarget.select()}
                    />
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => handleCopyLink(createdLink.link)}
                    >
                      {copied ? IconCheck : IconCopy}
                      <span>{copied ? 'Copiado' : 'Copiar'}</span>
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <form
                id="form-convidar-usuario"
                className="form-stack"
                onSubmit={handleCreateInvite}
                noValidate
              >
                {inviteError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{inviteError}</span>
                  </div>
                ) : null}

                <div className="field">
                  <label htmlFor={inviteNomeId} className="field-label">
                    Nome completo
                  </label>
                  <input
                    ref={inviteNomeRef}
                    id={inviteNomeId}
                    name="nome"
                    type="text"
                    className="input"
                    autoComplete="name"
                    value={inviteNome}
                    onChange={(event) => {
                      setInviteNome(event.target.value);
                      if (inviteNomeError) setInviteNomeError(null);
                    }}
                    aria-invalid={inviteNomeError ? 'true' : undefined}
                    aria-describedby={inviteNomeError ? inviteNomeErrorId : undefined}
                    disabled={inviteSubmitting}
                    required
                  />
                  {inviteNomeError ? (
                    <p id={inviteNomeErrorId} className="field-error">
                      {IconAlert}
                      <span>{inviteNomeError}</span>
                    </p>
                  ) : null}
                </div>

                <div className="field">
                  <label htmlFor={inviteEmailId} className="field-label">
                    E-mail
                  </label>
                  <input
                    ref={inviteEmailRef}
                    id={inviteEmailId}
                    name="email"
                    type="email"
                    className="input"
                    autoComplete="email"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={inviteEmail}
                    onChange={(event) => {
                      setInviteEmail(event.target.value);
                      if (inviteEmailError) setInviteEmailError(null);
                    }}
                    aria-invalid={inviteEmailError ? 'true' : undefined}
                    aria-describedby={inviteEmailError ? inviteEmailErrorId : undefined}
                    disabled={inviteSubmitting}
                    required
                  />
                  {inviteEmailError ? (
                    <p id={inviteEmailErrorId} className="field-error">
                      {IconAlert}
                      <span>{inviteEmailError}</span>
                    </p>
                  ) : null}
                </div>

                <div className="field">
                  <label htmlFor={invitePapelId} className="field-label">
                    Papel
                  </label>
                  <select
                    id={invitePapelId}
                    name="papel"
                    className="select"
                    value={invitePapel}
                    onChange={(event) => setInvitePapel(event.target.value as PapelInterno)}
                    disabled={inviteSubmitting}
                  >
                    {PAPEIS_INTERNOS.map((papel) => (
                      <option key={papel} value={papel}>
                        {PAPEL_LABEL[papel]}
                      </option>
                    ))}
                  </select>
                </div>
              </form>
            )}
          </ModalDialog>

          {/* Diálogo: Convidar corretor externo */}
          <ModalDialog
            open={brokerInviteOpen}
            title={createdLink ? createdLink.title : 'Convidar corretor para o portal'}
            description={
              createdLink
                ? `Compartilhe o link abaixo com ${createdLink.recipientName}. Ele expira em ${formatExpiration(createdLink.expiraEm)}.`
                : `Selecione um corretor da carteira para liberar acesso somente à própria produção. Piloto: ${totalCorretoresAtivos} de ${PORTAL_LIMITE_PILOTO_CORRETORES} corretores ativos.`
            }
            onClose={closeBrokerInviteDialog}
            footer={
              createdLink ? (
                <button type="button" className="btn btn-primary" onClick={closeBrokerInviteDialog}>
                  Concluir
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={closeBrokerInviteDialog}
                    disabled={brokerSubmitting}
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    form="form-convidar-corretor"
                    className="btn btn-primary"
                    disabled={brokerSubmitting || corretoresLoading}
                    aria-busy={brokerSubmitting}
                  >
                    {brokerSubmitting ? 'Gerando convite…' : 'Gerar convite de corretor'}
                  </button>
                </>
              )
            }
          >
            {createdLink ? (
              <>
                <div className="alert alert-success" role="status">
                  {IconCheck}
                  <span>
                    Link gerado com sucesso. Por segurança, ele não é enviado por e-mail e só é
                    exibido agora.
                  </span>
                </div>
                <div className="field">
                  <label htmlFor={linkInputId} className="field-label">
                    Link do convite
                  </label>
                  <div className="invite-link-box">
                    <input
                      ref={linkInputRef}
                      id={linkInputId}
                      type="text"
                      className="input"
                      value={createdLink.link}
                      readOnly
                      onFocus={(event) => event.currentTarget.select()}
                    />
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => handleCopyLink(createdLink.link)}
                    >
                      {copied ? IconCheck : IconCopy}
                      <span>{copied ? 'Copiado' : 'Copiar'}</span>
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <form
                id="form-convidar-corretor"
                className="form-stack"
                onSubmit={handleCreateBrokerInvite}
                noValidate
              >
                {totalCorretoresAtivos >= PORTAL_LIMITE_PILOTO_CORRETORES ? (
                  <div className="alert alert-warn" role="status">
                    {IconAlert}
                    <span>
                      Limite do piloto atingido ({totalCorretoresAtivos} de{' '}
                      {PORTAL_LIMITE_PILOTO_CORRETORES} corretores ativos). Para convidar novos
                      corretores antes do 2FA, desative um acesso existente.
                    </span>
                  </div>
                ) : null}

                {brokerInviteError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{brokerInviteError}</span>
                  </div>
                ) : null}

                {corretoresLoadError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{corretoresLoadError}</span>
                  </div>
                ) : null}

                <div className="field">
                  <label htmlFor={brokerCorretorIdInput} className="field-label">
                    Corretor da carteira
                  </label>
                  <select
                    ref={brokerCorretorRef}
                    id={brokerCorretorIdInput}
                    name="corretor_id"
                    className="select"
                    value={brokerCorretorId}
                    onChange={(event) => {
                      const id = event.target.value;
                      setBrokerCorretorId(id);
                      if (brokerCorretorError) setBrokerCorretorError(null);
                      const escolhido = corretoresOpcoes.find((c) => c.id === id);
                      if (escolhido && !brokerNome.trim()) {
                        setBrokerNome(escolhido.nome);
                      }
                    }}
                    aria-invalid={brokerCorretorError ? 'true' : undefined}
                    aria-describedby={brokerCorretorError ? brokerCorretorErrorId : undefined}
                    disabled={brokerSubmitting || corretoresLoading}
                    required
                  >
                    <option value="">
                      {corretoresLoading ? 'Carregando corretores…' : 'Selecione um corretor'}
                    </option>
                    {corretoresOpcoes.map((corretor) => (
                      <option key={corretor.id} value={corretor.id}>
                        {corretor.nome} ({ETAPA_LABEL[corretor.etapa]})
                      </option>
                    ))}
                  </select>
                  {brokerCorretorError ? (
                    <p id={brokerCorretorErrorId} className="field-error">
                      {IconAlert}
                      <span>{brokerCorretorError}</span>
                    </p>
                  ) : null}
                </div>

                <div className="field">
                  <label htmlFor={brokerNomeId} className="field-label">
                    Nome completo
                  </label>
                  <input
                    ref={brokerNomeRef}
                    id={brokerNomeId}
                    name="broker_nome"
                    type="text"
                    className="input"
                    autoComplete="name"
                    value={brokerNome}
                    onChange={(event) => {
                      setBrokerNome(event.target.value);
                      if (brokerNomeError) setBrokerNomeError(null);
                    }}
                    aria-invalid={brokerNomeError ? 'true' : undefined}
                    aria-describedby={brokerNomeError ? brokerNomeErrorId : undefined}
                    disabled={brokerSubmitting}
                    required
                  />
                  {brokerNomeError ? (
                    <p id={brokerNomeErrorId} className="field-error">
                      {IconAlert}
                      <span>{brokerNomeError}</span>
                    </p>
                  ) : null}
                </div>

                <div className="field">
                  <label htmlFor={brokerEmailId} className="field-label">
                    E-mail
                  </label>
                  <input
                    ref={brokerEmailRef}
                    id={brokerEmailId}
                    name="broker_email"
                    type="email"
                    className="input"
                    autoComplete="email"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={brokerEmail}
                    onChange={(event) => {
                      setBrokerEmail(event.target.value);
                      if (brokerEmailError) setBrokerEmailError(null);
                    }}
                    aria-invalid={brokerEmailError ? 'true' : undefined}
                    aria-describedby={brokerEmailError ? brokerEmailErrorId : undefined}
                    disabled={brokerSubmitting}
                    required
                  />
                  {brokerEmailError ? (
                    <p id={brokerEmailErrorId} className="field-error">
                      {IconAlert}
                      <span>{brokerEmailError}</span>
                    </p>
                  ) : null}
                </div>
              </form>
            )}
          </ModalDialog>

          {/* Diálogo: Confirmar Reemitir / Redefinir / (Des)ativar */}
          <ModalDialog
            open={confirmAction !== null}
            title={createdLink ? createdLink.title : (confirmMeta?.title ?? '')}
            description={
              createdLink
                ? `Compartilhe o novo link com ${createdLink.recipientName}. Ele expira em ${formatExpiration(createdLink.expiraEm)}.`
                : confirmMeta?.description
            }
            onClose={closeConfirmDialog}
            footer={
              createdLink ? (
                <button type="button" className="btn btn-primary" onClick={closeConfirmDialog}>
                  Fechar
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={closeConfirmDialog}
                    disabled={confirmSubmitting}
                  >
                    Cancelar
                  </button>
                  <button
                    type={confirmAction?.kind === 'resetar-2fa' ? 'submit' : 'button'}
                    form={confirmAction?.kind === 'resetar-2fa' ? 'form-resetar-2fa' : undefined}
                    className={confirmMeta?.danger ? 'btn btn-danger' : 'btn btn-primary'}
                    onClick={
                      confirmAction?.kind === 'resetar-2fa' ? undefined : handleConfirmSubmit
                    }
                    disabled={confirmSubmitting}
                    aria-busy={confirmSubmitting}
                  >
                    {confirmMeta?.confirmLabel}
                  </button>
                </>
              )
            }
          >
            {createdLink ? (
              <>
                <div className="alert alert-success" role="status">
                  {IconCheck}
                  <span>Novo link gerado. Copie e envie ao usuário.</span>
                </div>
                <div className="field">
                  <label htmlFor={linkInputId} className="field-label">
                    Link do convite
                  </label>
                  <div className="invite-link-box">
                    <input
                      ref={linkInputRef}
                      id={linkInputId}
                      type="text"
                      className="input"
                      value={createdLink.link}
                      readOnly
                      onFocus={(event) => event.currentTarget.select()}
                    />
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => handleCopyLink(createdLink.link)}
                    >
                      {copied ? IconCheck : IconCopy}
                      <span>{copied ? 'Copiado' : 'Copiar'}</span>
                    </button>
                  </div>
                </div>
              </>
            ) : confirmAction?.kind === 'resetar-2fa' ? (
              <form id="form-resetar-2fa" className="form-stack" onSubmit={resetar2fa}>
                {confirmError && (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{confirmError}</span>
                  </div>
                )}
                <label className="users-reset-check">
                  <input type="checkbox" required />
                  <span>Confirmei a identidade por canal conhecido</span>
                </label>
                <label className="field">
                  <span className="field-label">Sua senha</span>
                  <input
                    className="input"
                    name="senha"
                    type="password"
                    autoComplete="current-password"
                    required
                  />
                </label>
                <label className="field">
                  <span className="field-label">Seu código do autenticador</span>
                  <input
                    className="input"
                    name="codigo"
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    pattern="[0-9]{6}"
                    required
                  />
                </label>
              </form>
            ) : confirmError ? (
              <div className="alert alert-error" role="alert">
                {IconAlert}
                <span>{confirmError}</span>
              </div>
            ) : null}
          </ModalDialog>
        </div>
      </MotionConfig>
    </AppShell>
  );
}
