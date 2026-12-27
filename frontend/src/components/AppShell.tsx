import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { getIniciais, isPapelInterno, PAPEL_LABEL, podeGerirCarteira } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useTheme } from '../hooks/useTheme';
import { useResumoAlertas } from './alertas/alertas';
import { Link, useRouter } from '../router';
import { useAcessoMetas } from '../pages/metas/api';
import {
  IconAlert,
  IconBarChart,
  IconBriefcase,
  IconCalendar,
  IconCheck,
  IconChevronDown,
  IconClock,
  IconCompare,
  IconDashboard,
  IconDocument,
  IconHome,
  IconList,
  IconLogout,
  IconMenu,
  IconMoon,
  IconReport,
  IconSettings,
  IconShield,
  IconSidebar,
  IconSun,
  IconTarget,
  IconUpload,
  IconUsers,
} from './Icons';

const CORRETOR_DETALHE_RE = /^\/corretores\/[^/]+\/?$/;
const ROTA_METAS_RE = /^\/(metas|ponto)(\/|$)/;
const NAV_METAS_KEY = 'schmid-crm-nav-metas';

function navMetasLembrado(): boolean {
  try {
    return localStorage.getItem(NAV_METAS_KEY) === 'aberto';
  } catch {
    return false;
  }
}

const IconApis = (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <polyline points="16 18 22 12 16 6" />
    <polyline points="8 6 2 12 8 18" />
  </svg>
);

const IconRobos = (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
  </svg>
);

function referrerVeioDaBase(): boolean {
  if (typeof document === 'undefined' || !document.referrer) {
    return false;
  }
  try {
    return new URL(document.referrer).pathname.startsWith('/base-corretores');
  } catch {
    return document.referrer.includes('/base-corretores');
  }
}

interface AppShellProps {
  sectionTitle: string;
  sectionParent?: { to: string; label: string };
  wide?: boolean;
  children: ReactNode;
}

export function AppShell({ sectionTitle, sectionParent, wide = false, children }: AppShellProps) {
  const { user, signOut } = useAuth();
  const { location } = useRouter();
  const { theme, toggleTheme } = useTheme();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(false);
  const [metasAberto, setMetasAberto] = useState(
    () => ROTA_METAS_RE.test(location.pathname) || navMetasLembrado(),
  );

  const userMenuId = useId();
  const metasListaId = useId();
  const userMenuWrapRef = useRef<HTMLDivElement | null>(null);
  const userMenuTriggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!userMenuOpen) {
      return;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setUserMenuOpen(false);
        userMenuTriggerRef.current?.focus();
      }
    };

    const handlePointerDown = (event: MouseEvent) => {
      if (
        userMenuWrapRef.current &&
        event.target instanceof Node &&
        !userMenuWrapRef.current.contains(event.target)
      ) {
        setUserMenuOpen(false);
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handlePointerDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handlePointerDown);
    };
  }, [userMenuOpen]);

  const resumoAlertas = useResumoAlertas(isPapelInterno(user?.papel));
  const acessoMetas = useAcessoMetas(isPapelInterno(user?.papel) ? (user?.id ?? null) : null);

  if (!user) {
    return null;
  }

  const itensMetas = [
    { to: '/metas', label: 'Minhas metas', icone: IconTarget, ver: acessoMetas.comercial },
    { to: '/metas/equipe', label: 'Equipe', icone: IconUsers, ver: acessoMetas.metas },
    { to: '/metas/historico', label: 'Histórico', icone: IconCalendar, ver: acessoMetas.metas },
    { to: '/metas/relatorio', label: 'Relatório mensal', icone: IconReport, ver: acessoMetas.metas },
    { to: '/metas/importar', label: 'Importar vendas', icone: IconUpload, ver: acessoMetas.comercial },
    { to: '/ponto', label: 'Ponto', icone: IconClock, ver: acessoMetas.ponto },
    { to: '/metas/configuracao', label: 'Configuração', icone: IconSettings, ver: acessoMetas.editor },
  ].filter((item) => item.ver);
  // Com a barra lateral só de ícones não há rótulo para clicar: o grupo fica sempre visível.
  const metasVisivel = sidebarCollapsed || metasAberto;
  const alternarMetas = () => {
    const novo = !metasAberto;
    setMetasAberto(novo);
    try {
      localStorage.setItem(NAV_METAS_KEY, novo ? 'aberto' : 'fechado');
    } catch {
      // Sem localStorage (modo privado): só não lembra a escolha.
    }
  };
  const isGestor = user.papel === 'gestor';
  const canViewApis = podeGerirCarteira(user.papel);
  const hasCarteira = isPapelInterno(user.papel);
  const isCorretorDetalheRoute = CORRETOR_DETALHE_RE.test(location.pathname);
  const isCorretorVindoDaBase =
    isCorretorDetalheRoute &&
    (location.state?.from?.startsWith('/base-corretores') === true || referrerVeioDaBase());
  const isBaseRevisaoRoute =
    location.pathname === '/base-corretores/revisao' ||
    location.pathname === '/base-corretores/revisao/';
  const isBaseCorretoresRoute =
    isCorretorVindoDaBase ||
    location.pathname === '/base-corretores' ||
    (location.pathname.startsWith('/base-corretores/') && !isBaseRevisaoRoute);
  const isCarteiraRoute =
    !isCorretorVindoDaBase &&
    (location.pathname === '/corretores' || location.pathname.startsWith('/corretores/'));
  const isConferenciaRoute = /^\/producao\/conferencia\/?$/.test(location.pathname);
  const isProducaoRoute =
    !isConferenciaRoute &&
    (location.pathname === '/producao' || location.pathname.startsWith('/producao/'));
  const isCadastrosRoute =
    location.pathname === '/cadastros' || location.pathname.startsWith('/cadastros/');
  const isPainelRoute = location.pathname === '/painel' || location.pathname === '/painel/';
  const isAuditoriaRoute =
    location.pathname === '/auditoria' || location.pathname === '/auditoria/';
  const isApisRoute =
    location.pathname === '/apis' || location.pathname.startsWith('/apis/');
  const isAlertasRoute =
    location.pathname === '/alertas' || location.pathname.startsWith('/alertas/');
  const rotaLimpa = location.pathname.replace(/\/+$/, '');
  const initials = getIniciais(user.nome);
  const papelLabel = PAPEL_LABEL[user.papel];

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

      <div className={sidebarCollapsed ? 'app-shell sidebar-collapsed' : 'app-shell'}>
        <div
          className={mobileMenuOpen ? 'mobile-backdrop open' : 'mobile-backdrop'}
          aria-hidden="true"
          onClick={() => setMobileMenuOpen(false)}
        />

        <aside
          className={mobileMenuOpen ? 'sidebar mobile-open' : 'sidebar'}
          aria-label="Navegação principal"
        >
          <div className="sidebar-head">
            <Link
              to="/"
              className="brand-link"
              aria-label="CRM Schmid — Início"
              onClick={() => setMobileMenuOpen(false)}
            >
              <img
                className="brand-mark"
                src="/logo-schmid.jpg"
                alt=""
                aria-hidden="true"
                width={26}
                height={26}
              />
              <span className="brand-text">
                <span className="brand-name">Schmid</span>
                <span className="brand-sub">CRM interno</span>
              </span>
            </Link>

            <button
              type="button"
              className="icon-btn collapse-btn"
              onClick={() => setSidebarCollapsed((prev) => !prev)}
              aria-label="Recolher barra lateral"
            >
              {IconSidebar}
            </button>
          </div>

          <nav className="sidebar-nav" aria-label="Seções do sistema">
            <div>
              <div className="nav-group-label">Portal</div>
              <ul className="nav-list">
                <li>
                  <Link
                    to="/"
                    className="nav-item"
                    aria-current={location.pathname === '/' ? 'page' : undefined}
                    onClick={() => setMobileMenuOpen(false)}
                  >
                    {IconHome}
                    <span className="nav-label">Início</span>
                  </Link>
                </li>
                {hasCarteira ? (
                  <>
                    <li>
                      <Link
                        to="/corretores"
                        className="nav-item"
                        aria-current={isCarteiraRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconBriefcase}
                        <span className="nav-label">Carteira</span>
                      </Link>
                    </li>
                    <li>
                      <Link
                        to="/base-corretores"
                        className="nav-item"
                        aria-current={isBaseCorretoresRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconList}
                        <span className="nav-label">Base de Corretores</span>
                      </Link>
                    </li>
                    <li>
                      <Link
                        to="/base-corretores/revisao"
                        className="nav-item"
                        aria-current={isBaseRevisaoRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconCheck}
                        <span className="nav-label">Fila de revisão</span>
                      </Link>
                    </li>
                    <li>
                      <Link
                        to="/producao"
                        className="nav-item"
                        aria-current={isProducaoRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconBarChart}
                        <span className="nav-label">Produção</span>
                      </Link>
                    </li>
                    {canViewApis || acessoMetas.editor ? (
                      <li>
                        <Link
                          to="/producao/conferencia"
                          className="nav-item"
                          aria-current={isConferenciaRoute ? 'page' : undefined}
                          onClick={() => setMobileMenuOpen(false)}
                        >
                          {IconCompare}
                          <span className="nav-label">Conferência</span>
                        </Link>
                      </li>
                    ) : null}
                    <li>
                      <Link
                        to="/cadastros"
                        className="nav-item"
                        aria-current={isCadastrosRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconDocument}
                        <span className="nav-label">Cadastros</span>
                      </Link>
                    </li>
                    <li>
                      <Link
                        to="/alertas"
                        className="nav-item"
                        aria-current={isAlertasRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconAlert}
                        <span className="nav-label">Alertas</span>
                        {resumoAlertas && resumoAlertas.abertos > 0 ? (
                          <span
                            className={
                              resumoAlertas.urgentes > 0 ? 'nav-contador nav-contador-urgente' : 'nav-contador'
                            }
                            aria-label={`${resumoAlertas.abertos} abertos${
                              resumoAlertas.urgentes > 0 ? `, ${resumoAlertas.urgentes} urgentes` : ''
                            }`}
                          >
                            {resumoAlertas.abertos}
                          </span>
                        ) : null}
                      </Link>
                    </li>
                  </>
                ) : null}
              </ul>
            </div>

            {acessoMetas.ponto || acessoMetas.metas ? (
              <div>
                <button
                  type="button"
                  className="nav-group-label nav-group-toggle"
                  aria-expanded={metasVisivel}
                  aria-controls={metasListaId}
                  onClick={alternarMetas}
                >
                  <span>Metas e ponto</span>
                  {IconChevronDown}
                </button>
                <ul id={metasListaId} className="nav-list" hidden={!metasVisivel}>
                  {itensMetas.map((item) => (
                    <li key={item.to}>
                      <Link
                        to={item.to}
                        className="nav-item"
                        aria-current={rotaLimpa === item.to ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {item.icone}
                        <span className="nav-label">{item.label}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {hasCarteira || canViewApis ? (
              <div>
                <div className="nav-group-label">Administração</div>
                <ul className="nav-list">
                  {isGestor ? (
                    <>
                      <li>
                        <Link
                          to="/painel"
                          className="nav-item"
                          aria-current={isPainelRoute ? 'page' : undefined}
                          onClick={() => setMobileMenuOpen(false)}
                        >
                          {IconDashboard}
                          <span className="nav-label">Painel</span>
                        </Link>
                      </li>
                      <li>
                        <Link
                          to="/auditoria"
                          className="nav-item"
                          aria-current={isAuditoriaRoute ? 'page' : undefined}
                          onClick={() => setMobileMenuOpen(false)}
                        >
                          {IconShield}
                          <span className="nav-label">Auditoria</span>
                        </Link>
                      </li>
                      <li>
                        <Link
                          to="/usuarios"
                          className="nav-item"
                          aria-current={location.pathname === '/usuarios' ? 'page' : undefined}
                          onClick={() => setMobileMenuOpen(false)}
                        >
                          {IconUsers}
                          <span className="nav-label">Usuários</span>
                        </Link>
                      </li>
                    </>
                  ) : null}
                  {hasCarteira ? (
                    <li>
                      <Link
                        to="/robos"
                        className="nav-item"
                        aria-current={
                          /^\/robos(\/(estudio|pedidos))?\/*$/.test(location.pathname) ? 'page' : undefined
                        }
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconRobos}
                        <span className="nav-label">Robôs</span>
                      </Link>
                    </li>
                  ) : null}
                  {canViewApis ? (
                    <li>
                      <Link
                        to="/apis"
                        className="nav-item"
                        aria-current={isApisRoute ? 'page' : undefined}
                        onClick={() => setMobileMenuOpen(false)}
                      >
                        {IconApis}
                        <span className="nav-label">APIs</span>
                      </Link>
                    </li>
                  ) : null}
                </ul>
              </div>
            ) : null}
          </nav>

          <div className="sidebar-foot">
            <div className="user-chip">
              <div className="user-avatar" aria-hidden="true">
                {initials}
              </div>
              <div className="user-meta">
                <div className="user-name">{user.nome}</div>
                <div className="user-role">{papelLabel}</div>
              </div>
            </div>

            {sidebarCollapsed ? (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSidebarCollapsed(false)}
                aria-label="Expandir barra lateral"
              >
                {IconSidebar}
              </button>
            ) : null}
          </div>
        </aside>

        <div className="main-col">
          <header className="topbar">
            <div className="topbar-left">
              <button
                type="button"
                className="icon-btn mobile-menu-btn"
                onClick={() => setMobileMenuOpen((prev) => !prev)}
                aria-label={mobileMenuOpen ? 'Fechar menu lateral' : 'Abrir menu lateral'}
                aria-expanded={mobileMenuOpen}
              >
                {IconMenu}
              </button>
              <div className="breadcrumb" aria-label="Localização atual">
                <span className="crumb-muted">Schmid</span>
                {sectionParent ? (
                  <>
                    <span className="crumb-sep" aria-hidden="true">
                      /
                    </span>
                    <Link to={sectionParent.to} className="crumb-link">
                      {sectionParent.label}
                    </Link>
                  </>
                ) : null}
                <span className="crumb-sep" aria-hidden="true">
                  /
                </span>
                <span className="crumb-current">{sectionTitle}</span>
              </div>
            </div>

            <div className="topbar-right">
              <button
                type="button"
                className="icon-btn"
                onClick={toggleTheme}
                aria-label={
                  theme === 'dark' ? 'Ativar tema claro' : 'Ativar tema escuro'
                }
                title={theme === 'dark' ? 'Tema claro' : 'Tema escuro'}
              >
                {theme === 'dark' ? IconSun : IconMoon}
              </button>

              <div className="user-menu-wrap" ref={userMenuWrapRef}>
                <button
                  ref={userMenuTriggerRef}
                  type="button"
                  className="user-menu-trigger"
                  aria-expanded={userMenuOpen}
                  aria-controls={userMenuId}
                  onClick={() => setUserMenuOpen((prev) => !prev)}
                >
                  <span className="user-avatar" aria-hidden="true">
                    {initials}
                  </span>
                  <span>{user.nome}</span>
                  {IconChevronDown}
                </button>

                {userMenuOpen ? (
                  <div id={userMenuId} className="user-menu-dropdown">
                    <div className="user-menu-header">
                      <span className="user-menu-name">{user.nome}</span>
                      <span className="user-menu-email">{user.email}</span>
                      <div>
                        <span className="badge badge-neutral">{papelLabel}</span>
                      </div>
                    </div>

                    {(user.mfa_ativo || user.mfa_pendente) && (
                      <Link className="user-menu-item" to="/minha-conta">
                        Minha conta{user.mfa_pendente ? ' · 2FA pendente' : ''}
                      </Link>
                    )}
                    <Link className="user-menu-item" to="/trocar-senha">
                      Trocar senha
                    </Link>
                    <button
                      type="button"
                      className="user-menu-item user-menu-item-danger"
                      disabled={signingOut}
                      onClick={handleSignOut}
                    >
                      {IconLogout}
                      <span>{signingOut ? 'Saindo…' : 'Sair'}</span>
                    </button>
                    {signOutError ? (
                      <p className="user-menu-error" role="alert">
                        Não foi possível sair. Verifique a conexão e tente de novo.
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          </header>

          <main id="conteudo-principal" className="viewport" tabIndex={-1}>
            <div className={wide ? 'page-container page-container-wide' : 'page-container'}>
              {children}
            </div>
          </main>

          <footer className="statusbar">
            <div className="status-left">
              <span className="status-dot" aria-hidden="true" />
              <span>CRM Schmid · Ambiente interno</span>
            </div>
            <span>{papelLabel}</span>
          </footer>
        </div>
      </div>
    </>
  );
}
