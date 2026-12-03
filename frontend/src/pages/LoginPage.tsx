import { SegundoFator, type Desafio } from '../auth/SegundoFator';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { ApiError, login } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { IconAlert, IconEye, IconEyeOff, IconMoon, IconSun } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useTheme } from '../hooks/useTheme';
import { useRouter } from '../router';

const AUTH_BRAND_HEADER = (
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
      <p className="auth-brand-sub">Painel interno da corretora</p>
    </div>
  </header>
);

function formatWaitDuration(seconds: number | undefined): string {
  if (seconds === undefined || seconds <= 0) {
    return 'alguns minutos';
  }
  if (seconds < 60) {
    return seconds === 1 ? '1 segundo' : `${seconds} segundos`;
  }
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  const minText = minutes === 1 ? '1 minuto' : `${minutes} minutos`;
  if (remainder === 0) {
    return minText;
  }
  const secText = remainder === 1 ? '1 segundo' : `${remainder} segundos`;
  return `${minText} e ${secText}`;
}

export function LoginPage() {
  useDocumentTitle('Entrar');

  const { refreshSession } = useAuth();
  const { location, navigate } = useRouter();
  const { theme, toggleTheme } = useTheme();

  const [email, setEmail] = useState('');
  const [senha, setSenha] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [desafio, setDesafio] = useState<Desafio | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [senhaError, setSenhaError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const emailId = useId();
  const emailErrorId = useId();
  const senhaId = useId();
  const senhaErrorId = useId();

  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const tinhaDesafioRef = useRef(false);
  const emailRef = useRef<HTMLInputElement | null>(null);
  const senhaRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (desafio) {
      tinhaDesafioRef.current = true;
    } else if (tinhaDesafioRef.current || location.state?.from === '/convite') {
      tinhaDesafioRef.current = false;
      headingRef.current?.focus();
    }
  }, [desafio, location.state?.from]);

  const concluir = async () => {
    const me = await refreshSession();
    if (!me) {
      throw new Error('Sessão indisponível');
    }

    const from = location.state?.from;
    let targetPath = '/';
    if (me.papel === 'corretor') {
      targetPath =
        from && (from === '/portal' || from.startsWith('/portal/')) ? from : '/portal';
    } else if (
      from &&
      from.startsWith('/') &&
      from !== '/entrar' &&
      from !== '/convite' &&
      from !== '/portal' &&
      !from.startsWith('/portal/')
    ) {
      targetPath = from;
    }
    navigate(targetPath, { replace: true });
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);

    const trimmedEmail = email.trim();
    let nextEmailError: string | null = null;
    let nextSenhaError: string | null = null;

    if (!trimmedEmail) {
      nextEmailError = 'Informe seu e-mail.';
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      nextEmailError = 'Informe um endereço de e-mail válido.';
    }

    if (senha.length === 0) {
      nextSenhaError = 'Informe sua senha.';
    }

    setEmailError(nextEmailError);
    setSenhaError(nextSenhaError);

    if (nextEmailError) {
      emailRef.current?.focus();
      return;
    }
    if (nextSenhaError) {
      senhaRef.current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      const etapa = await login({
        email: trimmedEmail,
        senha,
        configurar_2fa: location.search === '?configurar-2fa',
      });
      setSenha('');
      if (etapa.etapa === 'concluido') await concluir();
      else setDesafio(etapa);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 429) {
          const waitText = formatWaitDuration(error.retryAfter);
          setFormError(
            `Muitas tentativas de acesso. Aguarde ${waitText} antes de tentar novamente.`,
          );
        } else if (error.status === 401 || error.status === 422) {
          setFormError('E-mail ou senha inválidos.');
        } else {
          setFormError('Não foi possível concluir o acesso agora. Tente novamente.');
        }
      } else {
        setFormError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (desafio) return (
    <main className="auth-page">
      <SegundoFator desafio={desafio} concluir={concluir} cancelar={() => setDesafio(null)} />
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
          {AUTH_BRAND_HEADER}

          <section className="auth-card" aria-labelledby="login-heading">
            <div className="auth-card-head">
              <h1 ref={headingRef} id="login-heading" className="auth-card-title" tabIndex={-1}>
                Entrar
              </h1>
              <p className="auth-card-desc">
                Use seu e-mail corporativo e senha para acessar o CRM.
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
                <label htmlFor={emailId} className="field-label">
                  E-mail
                </label>
                <input
                  ref={emailRef}
                  id={emailId}
                  name="email"
                  type="email"
                  className="input"
                  autoComplete="email"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={email}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    if (emailError) setEmailError(null);
                  }}
                  aria-invalid={emailError ? 'true' : undefined}
                  aria-describedby={emailError ? emailErrorId : undefined}
                  placeholder="nome@schmid.exemplo.test"
                  disabled={submitting}
                  required
                />
                {emailError ? (
                  <p id={emailErrorId} className="field-error">
                    {IconAlert}
                    <span>{emailError}</span>
                  </p>
                ) : null}
              </div>

              <div className="field">
                <label htmlFor={senhaId} className="field-label">
                  Senha
                </label>
                <div className="password-wrap">
                  <input
                    ref={senhaRef}
                    id={senhaId}
                    name="senha"
                    type={showPassword ? 'text' : 'password'}
                    className="input"
                    autoComplete="current-password"
                    value={senha}
                    onChange={(event) => {
                      setSenha(event.target.value);
                      if (senhaError) setSenhaError(null);
                    }}
                    aria-invalid={senhaError ? 'true' : undefined}
                    aria-describedby={senhaError ? senhaErrorId : undefined}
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
                {senhaError ? (
                  <p id={senhaErrorId} className="field-error">
                    {IconAlert}
                    <span>{senhaError}</span>
                  </p>
                ) : null}
              </div>

              <button
                type="submit"
                className="btn btn-primary btn-full"
                disabled={submitting}
                aria-busy={submitting}
              >
                {submitting ? 'Entrando…' : 'Entrar'}
              </button>
            </form>
          </section>

          <p className="auth-foot-note">
            Sem acesso ou esqueceu a senha? Solicite um novo convite ao gestor.
          </p>
        </main>
      </div>
    </>
  );
}
