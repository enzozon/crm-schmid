import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import {
  ApiError,
  atualizarUsuario,
  criarConvite,
  listUsuarios,
  redefinirAcesso,
  reemitirConvite,
} from '../api/client';
import {
  ESTADO_LABEL,
  getEstadoUsuario,
  getIniciais,
  PAPEIS_INTERNOS,
  PAPEL_LABEL,
  type EstadoUsuario,
  type LinkConviteResponse,
  type Papel,
  type UsuarioItem,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { IconAlert, IconCheck, IconCopy, IconPlus } from '../components/Icons';
import { ModalDialog } from '../components/ModalDialog';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';

type ConfirmAction =
  | { kind: 'reemitir'; user: UsuarioItem }
  | { kind: 'redefinir'; user: UsuarioItem }
  | { kind: 'toggle-ativo'; user: UsuarioItem };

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

const ESTADO_BADGE_CLASS: Record<EstadoUsuario, string> = {
  ativo: 'badge badge-success',
  pendente: 'badge badge-warn',
  inativo: 'badge badge-neutral',
};

export function UsersPage() {
  const { user: currentUser, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = currentUser?.papel === 'gestor';

  useDocumentTitle(isGestor ? 'Usuários' : 'Acesso restrito');

  const [users, setUsers] = useState<UsuarioItem[]>([]);
  const [loading, setLoading] = useState(isGestor);
  const [forbidden, setForbidden] = useState(!isGestor);
  const [pageError, setPageError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState('');
  const [savingRoleId, setSavingRoleId] = useState<string | null>(null);

  // Diálogo de convidar usuário
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteNome, setInviteNome] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [invitePapel, setInvitePapel] = useState<Papel>('comercial');
  const [inviteNomeError, setInviteNomeError] = useState<string | null>(null);
  const [inviteEmailError, setInviteEmailError] = useState<string | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviteSubmitting, setInviteSubmitting] = useState(false);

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
  const linkInputId = useId();

  const inviteNomeRef = useRef<HTMLInputElement | null>(null);
  const inviteEmailRef = useRef<HTMLInputElement | null>(null);
  const linkInputRef = useRef<HTMLInputElement | null>(null);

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
    setInviteOpen(false);
    setCreatedLink(null);
    setCopied(false);
  };

  const openConfirmDialog = (action: ConfirmAction) => {
    setConfirmError(null);
    setCreatedLink(null);
    setCopied(false);
    setConfirmAction(action);
  };

  const closeConfirmDialog = () => {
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
          setInviteError('Verifique os dados informados (nome, e-mail ou papel inválido).');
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

  const handleRoleChange = async (target: UsuarioItem, novoPapel: Papel) => {
    if (novoPapel === target.papel) {
      return;
    }
    setPageError(null);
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

  const handleConfirmSubmit = async () => {
    if (!confirmAction) {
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
  for (const u of users) {
    const estado = getEstadoUsuario(u);
    if (estado === 'ativo') totalAtivos += 1;
    else if (estado === 'pendente') totalPendentes += 1;
    else totalInativos += 1;
  }

  const confirmMeta = confirmAction
    ? confirmAction.kind === 'reemitir'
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
    <AppShell sectionTitle="Usuários">
      <div className="page-header">
        <div>
          <h1 className="page-title">Usuários</h1>
          <p className="page-desc">
            Gerencie convites, papéis e o estado de acesso da equipe interna.
          </p>
        </div>

        <button type="button" className="btn btn-primary" onClick={openInviteDialog}>
          {IconPlus}
          <span>Convidar usuário</span>
        </button>
      </div>

      <div className="sr-only" role="status" aria-live="polite">
        {statusMessage}
      </div>

      {pageError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
          {IconAlert}
          <span>{pageError}</span>
        </div>
      ) : null}

      <div className="summary-strip" aria-label="Resumo de usuários">
        <div className="summary-card">
          <span className="summary-label">Total</span>
          <span className="summary-value tabular">{users.length}</span>
        </div>
        <div className="summary-card">
          <span className="summary-label">Ativos</span>
          <span className="summary-value tabular">{totalAtivos}</span>
        </div>
        <div className="summary-card">
          <span className="summary-label">Pendentes</span>
          <span className="summary-value tabular">{totalPendentes}</span>
        </div>
        <div className="summary-card">
          <span className="summary-label">Inativos</span>
          <span className="summary-value tabular">{totalInativos}</span>
        </div>
      </div>

      <div className="table-wrap">
        {loading ? (
          <div className="empty-state" role="status" aria-live="polite">
            <p className="empty-desc">Carregando usuários…</p>
          </div>
        ) : users.length === 0 ? (
          <div className="empty-state">
            <h2 className="empty-title">Nenhum usuário encontrado</h2>
            <p className="empty-desc">
              Convide integrantes da equipe para liberar o acesso ao CRM.
            </p>
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">
                Usuários internos da Schmid Corretora
              </caption>
              <thead>
                <tr>
                  <th scope="col">Nome</th>
                  <th scope="col">E-mail</th>
                  <th scope="col">Papel</th>
                  <th scope="col">Estado</th>
                  <th scope="col">Ações</th>
                </tr>
              </thead>
              <tbody>
                {users.map((usuario) => {
                  const estado = getEstadoUsuario(usuario);
                  const isSelf = usuario.id === currentUser?.id;

                  return (
                    <tr key={usuario.id}>
                      <td>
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
                      <td className="mono">{usuario.email}</td>
                      <td>
                        <select
                          aria-label={`Papel de ${usuario.nome}`}
                          className="select select-compact"
                          value={usuario.papel}
                          disabled={savingRoleId === usuario.id}
                          onChange={(event) =>
                            handleRoleChange(usuario, event.target.value as Papel)
                          }
                        >
                          {PAPEIS_INTERNOS.map((papel) => (
                            <option key={papel} value={papel}>
                              {PAPEL_LABEL[papel]}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <span className={ESTADO_BADGE_CLASS[estado]}>
                          <span className="badge-dot" aria-hidden="true" />
                          <span>{ESTADO_LABEL[estado]}</span>
                        </span>
                      </td>
                      <td>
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
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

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
            <button
              type="button"
              className="btn btn-primary"
              onClick={closeInviteDialog}
            >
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
                Link gerado com sucesso. Por segurança, ele não é enviado por e-mail e só
                é exibido agora.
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
                onChange={(event) => setInvitePapel(event.target.value as Papel)}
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
            <button
              type="button"
              className="btn btn-primary"
              onClick={closeConfirmDialog}
            >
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
                type="button"
                className={confirmMeta?.danger ? 'btn btn-danger' : 'btn btn-primary'}
                onClick={handleConfirmSubmit}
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
        ) : confirmError ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>{confirmError}</span>
          </div>
        ) : null}
      </ModalDialog>
    </AppShell>
  );
}
