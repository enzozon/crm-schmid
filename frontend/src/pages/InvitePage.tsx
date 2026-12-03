import { SegundoFator, type Desafio } from '../auth/SegundoFator';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { aceitarConvite, ApiError, previewConvite } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { IconAlert, IconEye, IconEyeOff, IconMoon, IconSun } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useTheme } from '../hooks/useTheme';
import { extractInviteTokenFromHash, Link, useRouter } from '../router';

type InvitePhase = 'validating' | 'ready' | 'invalid' | 'error';

const MIN_PASSWORD_LENGTH = 12;
const MAX_PASSWORD_LENGTH = 256;

const INVITE_BRAND_HEADER = (
  <header className="auth-brand">
    <img
      className="auth-logo"
      src="/logo-schmid.jpg"
      alt=""
      aria-hidden="true"
      width={44}
      height={44}
    />
    <div>
      <p className="auth-brand-title">CRM Schmid</p>
      <p className="auth-brand-sub">Ativação de acesso interno</p>
    </div>
  </header>
);

export function InvitePage() {
  useDocumentTitle('Aceitar convite');

  const { refreshSession } = useAuth();
  const { navigate } = useRouter();
  const { theme, toggleTheme } = useTheme();

  // Lê o token do fragmento apenas uma vez para memória; a remoção da URL ocorre no efeito.
  const [token, setToken] = useState<string | null>(() =>
    extractInviteTokenFromHash(window.location.hash),
  );
  const [phase, setPhase] = useState<InvitePhase>(() => (token ? 'validating' : 'invalid'));
  const [inviteeName, setInviteeName] = useState('');

  const [senha, setSenha] = useState('');
  const [confirmacao, setConfirmacao] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [desafio, setDesafio] = useState<Desafio | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [senhaError, setSenhaError] = useState<string | null>(null);
  const [confirmacaoError, setConfirmacaoError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const senhaId = useId();
  const senhaHintId = useId();
  const senhaErrorId = useId();
  const confirmacaoId = useId();
  const confirmacaoErrorId = useId();

  const senhaRef = useRef<HTMLInputElement | null>(null);
  const confirmacaoRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(
        window.history.state,
        '',
        `${window.location.pathname}${window.location.search}`,
      );
    }
  }, []);

  useEffect(() => {
    if (!token) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    previewConvite(token, controller.signal)
      .then((preview) => {
        if (!active) return;
        setInviteeName(preview.nome);
        setPhase('ready');
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 404) {
          setPhase('invalid');
        } else {
          setPhase('error');
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [token]);

  const concluir = async () => {
    const me = await refreshSession();
    if (!me) {
      navigate('/entrar', { replace: true });
    } else if (me.papel === 'corretor') {
      navigate('/portal', { replace: true });
    } else {
      navigate('/', { replace: true });
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!token) {
      setPhase('invalid');
      return;
    }

    setFormError(null);
    let nextSenhaError: string | null = null;
    let nextConfirmacaoError: string | null = null;

    if (senha.length < MIN_PASSWORD_LENGTH) {
      nextSenhaError = `A senha deve ter pelo menos ${MIN_PASSWORD_LENGTH} caracteres.`;
    } else if (senha.length > MAX_PASSWORD_LENGTH) {
      nextSenhaError = `A senha deve ter no máximo ${MAX_PASSWORD_LENGTH} caracteres.`;
    }

    if (confirmacao !== senha) {
      nextConfirmacaoError = 'As senhas não conferem.';
    }

    setSenhaError(nextSenhaError);
    setConfirmacaoError(nextConfirmacaoError);

    if (nextSenhaError) {
      senhaRef.current?.focus();
      return;
    }
    if (nextConfirmacaoError) {
      confirmacaoRef.current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      const etapa = await aceitarConvite({ token, senha });
      setToken(null);
      setSenha('');
      setConfirmacao('');
      if (etapa.etapa === 'concluido') await concluir();
      else setDesafio(etapa);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 404) {
          setToken(null);
          setPhase('invalid');
        } else if (error.status === 422) {
          setSenhaError(
            `A senha deve ter entre ${MIN_PASSWORD_LENGTH} e ${MAX_PASSWORD_LENGTH} caracteres.`,
          );
          senhaRef.current?.focus();
        } else {
          setFormError('Não foi possível ativar sua conta agora. Tente novamente.');
        }
      } else {
        setFormError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const senhaDescribedBy = senhaError ? `${senhaHintId} ${senhaErrorId}` : senhaHintId;
  const senhaAtendeMinimo = senha.length >= MIN_PASSWORD_LENGTH && senha.length <= MAX_PASSWORD_LENGTH;

  if (desafio) return (
    <main className="auth-page">
      <SegundoFator
        desafio={desafio}
        concluir={concluir}
        cancelar={() => navigate('/entrar', { replace: true, state: { from: '/convite' } })}
      />
    </main>
  );

  return (
    <>
      <a href="#conteudo-principal" className="skip-link">
        Pular para o conteúdo principal
      </a>

      <div className="auth-page">
        <div className="auth-topbar">
          <button
            type="button"
            className="icon-btn"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Ativar tema claro' : 'Ativar tema escuro'}
          >
            {theme === 'dark' ? IconSun : IconMoon}
          </button>
        </div>

        <main id="conteudo-principal" className="auth-container" tabIndex={-1}>
          {INVITE_BRAND_HEADER}

          <section className="auth-card" aria-labelledby="convite-heading">
            {phase === 'validating' ? (
              <div role="status" aria-live="polite">
                <h1 id="convite-heading" className="auth-card-title">
                  Verificando convite…
                </h1>
                <p className="auth-card-desc">
                  Aguarde enquanto validamos o link de ativação.
                </p>
              </div>
            ) : null}

            {phase === 'invalid' ? (
              <>
                <div className="auth-card-head">
                  <h1 id="convite-heading" className="auth-card-title">
                    Convite inválido
                  </h1>
                </div>
                <div className="alert alert-error" role="alert">
                  {IconAlert}
                  <span>
                    Este convite é inválido, expirou ou já foi utilizado. Peça um novo
                    convite ao gestor da corretora.
                  </span>
                </div>
                <Link to="/entrar" className="btn btn-secondary btn-full">
                  Voltar para a tela de entrada
                </Link>
              </>
            ) : null}

            {phase === 'error' ? (
              <>
                <div className="auth-card-head">
                  <h1 id="convite-heading" className="auth-card-title">
                    Erro ao validar convite
                  </h1>
                </div>
                <div className="alert alert-error" role="alert">
                  {IconAlert}
                  <span>
                    Não foi possível verificar o convite agora. Tente recarregar a página
                    ou peça um novo link ao gestor.
                  </span>
                </div>
                <Link to="/entrar" className="btn btn-secondary btn-full">
                  Ir para a tela de entrada
                </Link>
              </>
            ) : null}

            {phase === 'ready' ? (
              <>
                <div className="auth-card-head">
                  <h1 id="convite-heading" className="auth-card-title">
                    Olá, {inviteeName}
                  </h1>
                  <p className="auth-card-desc">
                    Defina sua senha para concluir a ativação da sua conta no CRM Schmid.
                  </p>
                </div>

                {formError ? (
                  <div className="alert alert-error" role="alert">
                    {IconAlert}
                    <span>{formError}</span>
                  </div>
                ) : null}

                <form className="form-stack" onSubmit={handleSubmit} noValidate>
                  <div className="field">
                    <label htmlFor={senhaId} className="field-label">
                      Nova senha
                    </label>
                    <div className="password-wrap">
                      <input
                        ref={senhaRef}
                        id={senhaId}
                        name="senha"
                        type={showPassword ? 'text' : 'password'}
                        className="input"
                        autoComplete="new-password"
                        value={senha}
                        onChange={(event) => {
                          setSenha(event.target.value);
                          if (senhaError) setSenhaError(null);
                        }}
                        aria-invalid={senhaError ? 'true' : undefined}
                        aria-describedby={senhaDescribedBy}
                        disabled={submitting}
                        required
                      />
                      <button
                        type="button"
                        className="password-toggle"
                        aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}
                        aria-pressed={showPassword}
                        onClick={() => setShowPassword((prev) => !prev)}
                      >
                        {showPassword ? IconEyeOff : IconEye}
                      </button>
                    </div>
                    <p
                      id={senhaHintId}
                      className={
                        senhaAtendeMinimo ? 'field-hint field-hint-ok' : 'field-hint'
                      }
                    >
                      Mínimo de 12 caracteres (máximo de 256). Caracteres atuais:{' '}
                      <span className="tabular">{senha.length}</span>.
                    </p>
                    {senhaError ? (
                      <p id={senhaErrorId} className="field-error">
                        {IconAlert}
                        <span>{senhaError}</span>
                      </p>
                    ) : null}
                  </div>

                  <div className="field">
                    <label htmlFor={confirmacaoId} className="field-label">
                      Confirmar senha
                    </label>
                    <div className="password-wrap">
                      <input
                        ref={confirmacaoRef}
                        id={confirmacaoId}
                        name="confirmacao"
                        type={showConfirm ? 'text' : 'password'}
                        className="input"
                        autoComplete="new-password"
                        value={confirmacao}
                        onChange={(event) => {
                          setConfirmacao(event.target.value);
                          if (confirmacaoError) setConfirmacaoError(null);
                        }}
                        aria-invalid={confirmacaoError ? 'true' : undefined}
                        aria-describedby={confirmacaoError ? confirmacaoErrorId : undefined}
                        disabled={submitting}
                        required
                      />
                      <button
                        type="button"
                        className="password-toggle"
                        aria-label={
                          showConfirm
                            ? 'Ocultar confirmação de senha'
                            : 'Mostrar confirmação de senha'
                        }
                        aria-pressed={showConfirm}
                        onClick={() => setShowConfirm((prev) => !prev)}
                      >
                        {showConfirm ? IconEyeOff : IconEye}
                      </button>
                    </div>
                    {confirmacaoError ? (
                      <p id={confirmacaoErrorId} className="field-error">
                        {IconAlert}
                        <span>{confirmacaoError}</span>
                      </p>
                    ) : null}
                  </div>

                  <button
                    type="submit"
                    className="btn btn-primary btn-full"
                    disabled={submitting}
                    aria-busy={submitting}
                  >
                    {submitting ? 'Ativando acesso…' : 'Definir senha e entrar'}
                  </button>
                </form>
              </>
            ) : null}
          </section>
        </main>
      </div>
    </>
  );
}
