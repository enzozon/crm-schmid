import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { aceitarPortalTermo, getPortalTermo, type PortalTermo } from '../../api/portal';
import { useAuth } from '../../auth/AuthContext';
import {
  IconAlert,
  IconCheck,
  IconDocument,
  IconLogout,
  IconMoon,
  IconSun,
} from '../../components/Icons';
import { ProducaoErro } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useTheme } from '../../hooks/useTheme';
import { useRouter } from '../../router';

export function PortalTermoPage() {
  useDocumentTitle('Termo de uso · Portal do corretor');

  const { user, signOut, clearSession, markTermoAceito } = useAuth();
  const { navigate } = useRouter();
  const { theme, toggleTheme } = useTheme();

  const [termo, setTermo] = useState<PortalTermo | null>(null);
  const [settledKey, setSettledKey] = useState(-1);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const loading = settledKey !== reloadKey;

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getPortalTermo(controller.signal)
      .then((data) => {
        if (!active) return;
        if (data.aceito) {
          markTermoAceito();
          return;
        }
        setTermo(data);
        setLoadError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setLoadError('Não foi possível carregar o termo de uso agora.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(reloadKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadKey, markTermoAceito, handleUnauthorized]);

  const handleAccept = async () => {
    if (!termo || submitting) {
      return;
    }
    setSubmitError(null);
    setSubmitting(true);
    try {
      await aceitarPortalTermo(termo.versao);
      markTermoAceito();
    } catch (error: unknown) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 409) {
          setSubmitError(
            'Uma nova versão do termo foi publicada. Revise o texto atualizado e confirme o aceite.',
          );
          setReloadKey((k) => k + 1);
          return;
        }
        if (error.status === 403) {
          setSubmitError('Origem da solicitação não autorizada. Recarregue a página e tente novamente.');
          return;
        }
      }
      setSubmitError('Não foi possível registrar seu aceite agora. Tente novamente.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignOut = async () => {
    setSigningOut(true);
    try {
      await signOut();
    } catch {
      setSubmitError('Não foi possível sair agora. Verifique a conexão e tente novamente.');
      setSigningOut(false);
    }
  };

  const isRascunho = Boolean(termo?.texto && /RASCUNHO/i.test(termo.texto));

  return (
    <>
      <a href="#conteudo-principal" className="skip-link">
        Pular para o conteúdo principal
      </a>

      <div className="portal-termo-page">
        <header className="portal-topbar">
          <div className="portal-topbar-brand">
            <img
              className="brand-mark"
              src="/logo-schmid.jpg"
              alt=""
              aria-hidden="true"
              width={26}
              height={26}
            />
            <div className="portal-brand-meta">
              <span className="portal-brand-name">Portal do Corretor</span>
              {user?.nome ? <span className="portal-brand-sub">{user.nome}</span> : null}
            </div>
          </div>

          <div className="portal-topbar-actions">
            <button
              type="button"
              className="icon-btn"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Ativar tema claro' : 'Ativar tema escuro'}
            >
              {theme === 'dark' ? IconSun : IconMoon}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleSignOut}
              disabled={signingOut}
            >
              {IconLogout}
              <span>{signingOut ? 'Saindo…' : 'Sair'}</span>
            </button>
          </div>
        </header>

        <main id="conteudo-principal" className="portal-termo-main" tabIndex={-1}>
          <section className="portal-termo-card" aria-labelledby="termo-uso-heading">
            <div className="portal-termo-head">
              <div className="portal-termo-title-row">
                <span className="portal-termo-icon" aria-hidden="true">
                  {IconDocument}
                </span>
                <div>
                  <h1 id="termo-uso-heading" className="page-title">
                    Termo de uso do portal
                  </h1>
                  <p className="page-desc">
                    Leia e aceite o termo abaixo para liberar o acesso à sua produção.
                  </p>
                </div>
              </div>

              {termo ? (
                <div className="row-actions">
                  <span className="badge badge-neutral">Versão {termo.versao}</span>
                  {isRascunho ? <span className="badge badge-warn">RASCUNHO</span> : null}
                </div>
              ) : null}
            </div>

            {submitError ? (
              <div className="alert alert-error" role="alert">
                {IconAlert}
                <span>{submitError}</span>
              </div>
            ) : null}

            {loading ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando termo de uso…</p>
              </div>
            ) : loadError || !termo ? (
              <ProducaoErro
                mensagem={loadError ?? 'Não foi possível carregar o termo de uso.'}
                onRetry={() => setReloadKey((k) => k + 1)}
              />
            ) : (
              <>
                <div
                  className="portal-termo-scroll"
                  role="region"
                  aria-label="Texto do termo de uso"
                  tabIndex={0}
                >
                  {termo.texto}
                </div>

                <div className="portal-termo-foot">
                  <p className="field-hint">
                    Ao confirmar, seu aceite fica registrado na versão {termo.versao}.
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary portal-termo-accept-btn"
                    onClick={handleAccept}
                    disabled={submitting}
                    aria-busy={submitting}
                  >
                    {IconCheck}
                    <span>{submitting ? 'Registrando aceite…' : 'Li e aceito'}</span>
                  </button>
                </div>
              </>
            )}
          </section>
        </main>
      </div>
    </>
  );
}
