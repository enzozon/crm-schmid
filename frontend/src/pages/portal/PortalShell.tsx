import { useId, useState, type ReactNode } from 'react';
import { formatarSeguradora } from '../../api/portal';
import { useAuth } from '../../auth/AuthContext';
import {
  IconBarChart,
  IconCompare,
  IconList,
  IconLogout,
  IconMoon,
  IconSun,
  IconTrendingUp,
} from '../../components/Icons';
import { useTheme } from '../../hooks/useTheme';
import { Link, useRouter } from '../../router';
import { usePortal } from './PortalContext';

interface PortalShellProps {
  children: ReactNode;
}

const PORTAL_TABS = [
  { to: '/portal', label: 'Produção', icon: IconBarChart },
  { to: '/portal/evolucao', label: 'Evolução', icon: IconTrendingUp },
  { to: '/portal/comparativo', label: 'Comparativo', icon: IconCompare },
  { to: '/portal/parcelas', label: 'Parcelas', icon: IconList },
] as const;

function isPortalTabActive(pathname: string, to: string): boolean {
  const clean = pathname.replace(/\/+$/, '') || '/';
  return clean === to;
}

export function PortalShell({ children }: PortalShellProps) {
  const { user, signOut } = useAuth();
  const { location } = useRouter();
  const { theme, toggleTheme } = useTheme();
  const { referencias, seguradora, setSeguradora, seguradoraAtual, corretorNome } = usePortal();

  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(false);
  const seguradoraSelectId = useId();

  if (!user) {
    return null;
  }

  const displayName = corretorNome || user.nome;
  const seguradoras = referencias?.seguradoras ?? [];

  const handleSignOut = async () => {
    setSigningOut(true);
    setSignOutError(false);
    try {
      await signOut();
    } catch {
      setSignOutError(true);
      setSigningOut(false);
    }
  };

  return (
    <>
      <a href="#conteudo-principal" className="skip-link">
        Pular para o conteúdo principal
      </a>

      <div className="portal-shell">
        <header className="portal-topbar">
          <div className="portal-topbar-brand">
            <Link to="/portal" className="brand-link" aria-label="Portal do Corretor — Minha produção">
              <img
                className="brand-mark"
                src="/logo-schmid.jpg"
                alt=""
                aria-hidden="true"
                width={26}
                height={26}
              />
              <span className="portal-brand-meta">
                <span className="portal-brand-name">{displayName}</span>
                <span className="portal-brand-sub">Portal do corretor</span>
              </span>
            </Link>
          </div>

          <div className="portal-topbar-actions">
            {seguradoras.length > 1 ? (
              <div className="portal-seguradora-wrap">
                <label htmlFor={seguradoraSelectId} className="sr-only">
                  Seguradora
                </label>
                <select
                  id={seguradoraSelectId}
                  aria-label="Seguradora"
                  className="select select-compact portal-seguradora-select"
                  value={seguradora}
                  onChange={(event) => setSeguradora(event.target.value)}
                >
                  {seguradoras.map((seg) => (
                    <option key={seg.codigo} value={seg.codigo}>
                      {formatarSeguradora(seg.codigo)}
                    </option>
                  ))}
                </select>
              </div>
            ) : seguradoraAtual ? (
              <span className="badge badge-neutral portal-seguradora-badge">
                {formatarSeguradora(seguradoraAtual.codigo)}
              </span>
            ) : null}

            <button
              type="button"
              className="icon-btn"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Ativar tema claro' : 'Ativar tema escuro'}
              title={theme === 'dark' ? 'Tema claro' : 'Tema escuro'}
            >
              {theme === 'dark' ? IconSun : IconMoon}
            </button>

            {(user?.mfa_ativo || user?.mfa_pendente) && (
              <Link className="btn btn-secondary btn-sm" to="/minha-conta">
                Minha conta{user.mfa_pendente ? ' · 2FA pendente' : ''}
              </Link>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm portal-signout-btn"
              onClick={handleSignOut}
              disabled={signingOut}
            >
              {IconLogout}
              <span>{signingOut ? 'Saindo…' : 'Sair'}</span>
            </button>
          </div>
        </header>

        <nav className="portal-desktop-nav" aria-label="Navegação do portal">
          <div className="portal-desktop-nav-inner">
            {PORTAL_TABS.map((tab) => (
              <Link
                key={tab.to}
                to={tab.to}
                className="portal-desktop-tab"
                aria-current={isPortalTabActive(location.pathname, tab.to) ? 'page' : undefined}
              >
                {tab.icon}
                <span>{tab.label}</span>
              </Link>
            ))}
          </div>
        </nav>

        <main id="conteudo-principal" className="portal-main" tabIndex={-1}>
          <div className="portal-container">
            {signOutError ? (
              <div className="alert alert-error" role="alert" style={{ marginBottom: '12px' }}>
                <span>Não foi possível sair. Verifique a conexão e tente de novo.</span>
              </div>
            ) : null}
            {children}
          </div>
        </main>

        <nav className="portal-bottom-nav" aria-label="Abas do portal">
          {PORTAL_TABS.map((tab) => (
            <Link
              key={tab.to}
              to={tab.to}
              className="portal-bottom-tab"
              aria-current={isPortalTabActive(location.pathname, tab.to) ? 'page' : undefined}
            >
              {tab.icon}
              <span>{tab.label}</span>
            </Link>
          ))}
        </nav>
      </div>
    </>
  );
}
