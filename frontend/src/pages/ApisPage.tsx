import { MotionConfig } from 'motion/react';
import { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { podeGerirCarteira } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { Folha } from '../components/comum/Folha';
import { Sanfona, type ItemSanfona } from '../components/comum/Sanfona';
import { IconArrowLeft, IconClose, IconLink, IconList, IconSearch } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';
import { MarkdownView } from './apis/MarkdownView';
import { RouteSchemaPanel } from './apis/RouteSchemaPanel';
import './apis/apis.css';
import { getRouteSchemaInfo, type OpenApiDocument } from './apis/openapiSchema';
import {
  filterApiModules,
  parseApiDocsMap,
  parseApisAnchor,
  splitMarkdownSections,
  type HttpMethod,
} from './apis/parseApiDocs';

const RAW_API_DOCS = import.meta.glob('../../../docs/api/*.md', {
  query: '?raw',
  eager: true,
});

const RAW_OPENAPI = import.meta.glob<OpenApiDocument>('../../../backend/openapi.json', {
  import: 'default',
  eager: true,
});

const DEFAULT_OPENAPI: OpenApiDocument = Object.values(RAW_OPENAPI)[0] ?? {
  paths: {},
  components: { schemas: {} },
};

const METHOD_CHIP_CLASS: Record<HttpMethod, string> = {
  GET: 'method-chip method-chip-get',
  POST: 'method-chip method-chip-post',
  PUT: 'method-chip method-chip-put',
  PATCH: 'method-chip method-chip-patch',
  DELETE: 'method-chip method-chip-delete',
};

export interface ApisPageProps {
  docsOverride?: Record<string, unknown>;
  openApiOverride?: OpenApiDocument;
}

export function ApisPage({ docsOverride, openApiOverride }: ApisPageProps = {}) {
  const { user } = useAuth();
  const { location, navigate } = useRouter();
  const canViewApis = podeGerirCarteira(user?.papel);

  useDocumentTitle(canViewApis ? 'APIs' : 'Acesso restrito');

  const searchInputId = useId();
  const [searchQuery, setSearchQuery] = useState('');
  const [folhaAberta, setFolhaAberta] = useState(false);
  const [outroState, setOutroState] = useState<{ slug: string; id: string | null }>({
    slug: '',
    id: null,
  });
  const [browserHash, setBrowserHash] = useState(() =>
    typeof window !== 'undefined' ? window.location.hash : location.hash,
  );

  // Sincroniza quando o hash muda diretamente pela barra de endereço
  useEffect(() => {
    const onHashChange = () => {
      setBrowserHash(window.location.hash);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => {
      window.removeEventListener('hashchange', onHashChange);
    };
  }, []);

  // window.location.hash é sempre o atual (navigate e barra de endereço); browserHash só força o re-render
  const effectiveHash =
    (typeof window !== 'undefined' ? window.location.hash : '') || browserHash || location.hash;

  const modules = useMemo(
    () => parseApiDocsMap(docsOverride ?? RAW_API_DOCS),
    [docsOverride],
  );

  const openApiDoc = openApiOverride ?? DEFAULT_OPENAPI;

  const anchor = useMemo(
    () => parseApisAnchor(location.pathname, effectiveHash),
    [location.pathname, effectiveHash],
  );

  const [manualModuleSlug, setManualModuleSlug] = useState<string | null>(null);

  const filteredModules = useMemo(
    () => filterApiModules(modules, searchQuery),
    [modules, searchQuery],
  );

  const activeEntry = useMemo(() => {
    if (filteredModules.length === 0) {
      return null;
    }
    if (anchor.moduleSlug) {
      const byAnchor = filteredModules.find((item) => item.module.slug === anchor.moduleSlug);
      if (byAnchor) {
        return byAnchor;
      }
    }
    if (manualModuleSlug) {
      const byManual = filteredModules.find((item) => item.module.slug === manualModuleSlug);
      if (byManual) {
        return byManual;
      }
    }
    return filteredModules[0] ?? null;
  }, [filteredModules, anchor.moduleSlug, manualModuleSlug]);

  const activeModule = activeEntry?.module ?? null;
  const visibleRoutes = activeEntry?.matchingRoutes ?? [];
  const activeModuleSlug = activeModule?.slug ?? '';
  const outroAberto = outroState.slug === activeModuleSlug ? outroState.id : null;

  const handleSelectModule = useCallback(
    (moduleSlug: string) => {
      setManualModuleSlug(moduleSlug);
      setFolhaAberta(false);
      setBrowserHash(`#/apis/${moduleSlug}`);
      navigate(`/apis#/apis/${moduleSlug}`);
      const viewport = document.querySelector('.viewport');
      if (viewport && typeof viewport.scrollTo === 'function') {
        viewport.scrollTo({ top: 0 });
      }
    },
    [navigate],
  );

  const outroSections = useMemo(
    () =>
      activeModule && !searchQuery.trim()
        ? splitMarkdownSections(activeModule.outroMarkdown)
        : [],
    [activeModule, searchQuery],
  );

  const handleNavigateAnchor = useCallback(
    (targetId: string) => {
      const section = outroSections.find((sec) => sec.headingIds.includes(targetId));
      if (section && activeModuleSlug) {
        setOutroState({ slug: activeModuleSlug, id: section.id });
        window.setTimeout(() => {
          const el = document.getElementById(targetId);
          if (el && typeof el.scrollIntoView === 'function') {
            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        }, 60);
        return;
      }
      const el = document.getElementById(targetId);
      if (el && typeof el.scrollIntoView === 'function') {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    },
    [outroSections, activeModuleSlug],
  );

  const sanfonaItens: ItemSanfona[] = useMemo(
    () =>
      outroSections.map((sec) => ({
        id: sec.id,
        estado: 'fora',
        titulo: sec.title,
        conteudo: (
          <MarkdownView
            markdown={sec.markdown}
            onSelectModule={handleSelectModule}
            onNavigateAnchor={handleNavigateAnchor}
          />
        ),
      })),
    [outroSections, handleSelectModule, handleNavigateAnchor],
  );

  // Rola até a âncora da rota quando #/apis/<modulo>/<rota> muda
  useEffect(() => {
    if (!canViewApis || !anchor.moduleSlug || !anchor.routeSlug) {
      return;
    }
    const elementId = `rota-${anchor.moduleSlug}-${anchor.routeSlug}`;
    const el = document.getElementById(elementId);
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [canViewApis, anchor.moduleSlug, anchor.routeSlug, activeModule?.slug]);

  const totalRoutesCount = useMemo(
    () => modules.reduce((acc, m) => acc + m.routes.length, 0),
    [modules],
  );

  const totalFilteredRoutes = useMemo(
    () => filteredModules.reduce((acc, item) => acc + item.matchingRoutes.length, 0),
    [filteredModules],
  );

  const activeIndex = activeModule
    ? filteredModules.findIndex((item) => item.module.slug === activeModule.slug)
    : -1;
  const prevModule = activeIndex > 0 ? (filteredModules[activeIndex - 1]?.module ?? null) : null;
  const nextModule =
    activeIndex >= 0 && activeIndex < filteredModules.length - 1
      ? (filteredModules[activeIndex + 1]?.module ?? null)
      : null;

  if (!canViewApis) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <div className="apis-pagina">
          <section className="surface-card apis-card" aria-labelledby="acesso-restrito-heading">
            <h1 id="acesso-restrito-heading" className="page-title">
              Acesso restrito
            </h1>
            <p className="surface-card-desc">
              403 — Você não tem permissão para acessar a documentação das APIs. Esta área é
              exclusiva para perfis gestor e administrativo da Schmid Corretora.
            </p>
            <div>
              <Link to="/" className="btn btn-secondary">
                Voltar ao início
              </Link>
            </div>
          </section>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="APIs" wide>
      <MotionConfig reducedMotion="user">
        <div className="apis-pagina">
          <div className="page-header">
            <div>
              <h1 className="page-title">Documentação das APIs</h1>
              <p className="page-desc">
                Contratos HTTP, parâmetros, exemplos e schemas OpenAPI ({totalRoutesCount}{' '}
                {totalRoutesCount === 1 ? 'operação' : 'operações'} em {modules.length} módulos).
              </p>
            </div>
          </div>

          <div className="apis-layout">
            <aside className="apis-sidebar" aria-label="Módulos e rotas da API">
              <div className="apis-sidebar-search">
                <div className="field">
                  <label htmlFor={searchInputId} className="sr-only">
                    Buscar por caminho, método ou texto
                  </label>
                  <div className="apis-search-box">
                    <span className="apis-search-icon">{IconSearch}</span>
                    <input
                      id={searchInputId}
                      type="search"
                      className="input apis-search-input"
                      placeholder="Buscar rota, método ou texto…"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                    />
                    {searchQuery ? (
                      <button
                        type="button"
                        className="apis-search-clear"
                        aria-label="Limpar busca"
                        onClick={() => setSearchQuery('')}
                      >
                        {IconClose}
                      </button>
                    ) : null}
                  </div>
                </div>

                {searchQuery.trim() ? (
                  <p className="apis-search-status tabular" role="status">
                    {filteredModules.length === 0
                      ? 'Nenhum módulo ou rota encontrado.'
                      : `${filteredModules.length} ${filteredModules.length === 1 ? 'módulo' : 'módulos'} · ${totalFilteredRoutes} ${totalFilteredRoutes === 1 ? 'rota' : 'rotas'}`}
                  </p>
                ) : null}

                <div className="apis-mobile-nav">
                  <button
                    type="button"
                    className="btn btn-secondary apis-mobile-nav-btn"
                    onClick={() => setFolhaAberta(true)}
                  >
                    <span className="apis-mobile-nav-label">
                      {IconList}
                      <span>{activeModule ? activeModule.title : 'Módulos e rotas'}</span>
                    </span>{' '}
                    <span className="badge badge-neutral tabular">
                      {activeModule
                        ? activeModule.routes.length > 0
                          ? `${visibleRoutes.length} ${visibleRoutes.length === 1 ? 'rota' : 'rotas'}`
                          : 'Visão geral'
                        : 'Índice'}
                    </span>
                  </button>
                </div>
              </div>

              {filteredModules.length > 0 ? (
                <div className="apis-nav-desktop">
                  {activeModule && visibleRoutes.length > 0 ? (
                    <>
                      <div className="apis-nav-section">
                        <div className="apis-nav-heading">
                          <span>Rotas · {activeModule.title}</span>
                          <span className="tabular">{visibleRoutes.length}</span>
                        </div>
                        <ul className="apis-route-list" aria-label={`Rotas de ${activeModule.title}`}>
                          {visibleRoutes.map((route) => {
                            const isCurrentRoute =
                              anchor.moduleSlug === activeModule.slug &&
                              anchor.routeSlug === route.slug;
                            return (
                              <li key={`${route.method}-${route.path}`}>
                                <Link
                                  to={route.anchorHref}
                                  className={
                                    isCurrentRoute ? 'apis-route-link active' : 'apis-route-link'
                                  }
                                  onClick={() =>
                                    setBrowserHash(`#/apis/${activeModule.slug}/${route.slug}`)
                                  }
                                  title={`${route.method} ${route.path}`}
                                >
                                  <span className={`${METHOD_CHIP_CLASS[route.method]} method-chip-sm`}>
                                    {route.method}
                                  </span>{' '}
                                  <span className="apis-route-link-path mono">{route.path}</span>
                                </Link>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                      <div className="apis-route-nav-divider" aria-hidden="true" />
                    </>
                  ) : null}

                  <div className="apis-nav-section">
                    <div className="apis-nav-heading">
                      <span>Módulos</span>
                      <span className="tabular">{filteredModules.length}</span>
                    </div>
                    <ul className="apis-module-list" aria-label="Lista de módulos da API">
                      {filteredModules.map(({ module, matchingRoutes }) => {
                        const isActive = activeModule?.slug === module.slug;
                        const routeCount = searchQuery.trim()
                          ? matchingRoutes.length
                          : module.routes.length;
                        return (
                          <li key={module.slug}>
                            <button
                              type="button"
                              className={isActive ? 'apis-module-btn active' : 'apis-module-btn'}
                              aria-current={isActive ? 'true' : undefined}
                              onClick={() => handleSelectModule(module.slug)}
                            >
                              <span className="apis-module-btn-top">
                                <span className="apis-module-name">{module.title}</span>
                                {module.routes.length > 0 ? (
                                  <span className="apis-module-count tabular">{routeCount}</span>
                                ) : null}
                              </span>
                              {module.summary ? (
                                <span className="apis-module-summary">{module.summary}</span>
                              ) : null}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                </div>
              ) : null}
            </aside>

            <div className="apis-content">
              {!activeModule ? (
                <section className="apis-card empty-state" aria-label="Sem resultados">
                  <h2 className="empty-title">Nenhuma rota encontrada</h2>
                  <p className="empty-desc">
                    Não há módulos ou endpoints que correspondam a “{searchQuery}”.
                  </p>
                  <div className="row-actions">
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setSearchQuery('')}
                    >
                      Limpar busca
                    </button>
                  </div>
                </section>
              ) : (
                <>
                  <header className="apis-module-hero">
                    <div className="apis-module-hero-top">
                      <h2 className="apis-module-title">{activeModule.title}</h2>
                      {activeModule.routes.length > 0 ? (
                        <span className="badge badge-neutral tabular">
                          {searchQuery.trim() && visibleRoutes.length !== activeModule.routes.length
                            ? `${visibleRoutes.length} de ${activeModule.routes.length} rotas`
                            : `${visibleRoutes.length} ${visibleRoutes.length === 1 ? 'rota' : 'rotas'}`}
                        </span>
                      ) : (
                        <span className="badge badge-neutral">Visão geral</span>
                      )}
                    </div>
                    {activeModule.summary ? (
                      <p className="apis-module-lead">{activeModule.summary}</p>
                    ) : null}
                  </header>

                  {activeModule.introMarkdown ? (
                    <section
                      className="apis-doc-card"
                      aria-label={`Introdução de ${activeModule.title}`}
                    >
                      <MarkdownView
                        markdown={activeModule.introMarkdown}
                        onSelectModule={handleSelectModule}
                        onNavigateAnchor={handleNavigateAnchor}
                      />
                    </section>
                  ) : null}

                  {visibleRoutes.map((route) => {
                    const isHighlighted =
                      anchor.moduleSlug === activeModule.slug && anchor.routeSlug === route.slug;
                    const schemaInfo = getRouteSchemaInfo(openApiDoc, route.method, route.path);

                    return (
                      <article
                        key={`${route.method}-${route.path}`}
                        id={route.elementId}
                        className={
                          isHighlighted ? 'apis-route-card highlighted' : 'apis-route-card'
                        }
                        aria-label={`${route.method} ${route.path}`}
                      >
                        <div className="apis-route-header">
                          <div className="apis-route-title-row">
                            <span className={METHOD_CHIP_CLASS[route.method]}>{route.method}</span>
                            <h3 className="apis-route-heading mono">{route.path}</h3>
                          </div>
                          <Link
                            to={route.anchorHref}
                            className="apis-anchor-link mono"
                            onClick={() =>
                              setBrowserHash(`#/apis/${activeModule.slug}/${route.slug}`)
                            }
                            aria-label={`Âncora para ${route.method} ${route.path}`}
                          >
                            {IconLink}
                            <span>#{`/apis/${activeModule.slug}/${route.slug}`}</span>
                          </Link>
                        </div>

                        <MarkdownView
                          markdown={route.bodyMarkdown}
                          onSelectModule={handleSelectModule}
                          onNavigateAnchor={handleNavigateAnchor}
                        />

                        <RouteSchemaPanel
                          schemaInfo={schemaInfo}
                          method={route.method}
                          path={route.path}
                        />
                      </article>
                    );
                  })}

                  {sanfonaItens.length > 0 ? (
                    <section
                      className="apis-outro-section"
                      aria-label={`Modelos e regras de ${activeModule.title}`}
                    >
                      <Sanfona
                        itens={sanfonaItens}
                        aberto={outroAberto}
                        onAbrir={(id) => setOutroState({ slug: activeModuleSlug, id })}
                      />
                    </section>
                  ) : null}

                  {!searchQuery.trim() && (prevModule || nextModule) ? (
                    <nav className="apis-module-pager" aria-label="Navegação entre módulos">
                      {prevModule ? (
                        <button
                          type="button"
                          className="btn btn-secondary apis-pager-btn"
                          onClick={() => handleSelectModule(prevModule.slug)}
                        >
                          {IconArrowLeft}
                          <span>Anterior: {prevModule.title}</span>
                        </button>
                      ) : (
                        <span />
                      )}
                      {nextModule ? (
                        <button
                          type="button"
                          className="btn btn-secondary apis-pager-btn"
                          onClick={() => handleSelectModule(nextModule.slug)}
                        >
                          <span>Próximo: {nextModule.title}</span>
                        </button>
                      ) : null}
                    </nav>
                  ) : null}
                </>
              )}
            </div>
          </div>

          <Folha
            aberta={folhaAberta}
            rotulo="Módulos e rotas da API"
            onFechar={() => setFolhaAberta(false)}
          >
            <div className="apis-folha-conteudo">
              <div className="apis-folha-head">
                <h2 className="apis-folha-title">Módulos e rotas</h2>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setFolhaAberta(false)}
                >
                  Fechar
                </button>
              </div>

              {activeModule && visibleRoutes.length > 0 ? (
                <div className="apis-nav-section">
                  <div className="apis-nav-heading">
                    <span>Rotas · {activeModule.title}</span>
                    <span className="tabular">{visibleRoutes.length}</span>
                  </div>
                  <ul className="apis-folha-list" aria-label={`Rotas no índice de ${activeModule.title}`}>
                    {visibleRoutes.map((route) => {
                      const isCurrentRoute =
                        anchor.moduleSlug === activeModule.slug &&
                        anchor.routeSlug === route.slug;
                      return (
                        <li key={`folha-${route.method}-${route.path}`}>
                          <Link
                            to={route.anchorHref}
                            className={
                              isCurrentRoute ? 'apis-route-link active' : 'apis-route-link'
                            }
                            onClick={() => {
                              setBrowserHash(`#/apis/${activeModule.slug}/${route.slug}`);
                              setFolhaAberta(false);
                            }}
                          >
                            <span className={`${METHOD_CHIP_CLASS[route.method]} method-chip-sm`}>
                              {route.method}
                            </span>{' '}
                            <span className="apis-route-link-path mono">{route.path}</span>
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : null}

              <div className="apis-nav-section">
                <div className="apis-nav-heading">
                  <span>Módulos</span>
                  <span className="tabular">{filteredModules.length}</span>
                </div>
                {filteredModules.length === 0 ? (
                  <p className="apis-nav-empty">Nenhum módulo encontrado para “{searchQuery}”.</p>
                ) : (
                  <ul className="apis-folha-list" aria-label="Módulos no índice">
                    {filteredModules.map(({ module, matchingRoutes }) => {
                      const isActive = activeModule?.slug === module.slug;
                      const routeCount = searchQuery.trim()
                        ? matchingRoutes.length
                        : module.routes.length;
                      return (
                        <li key={`folha-mod-${module.slug}`}>
                          <button
                            type="button"
                            className={isActive ? 'apis-module-btn active' : 'apis-module-btn'}
                            aria-current={isActive ? 'true' : undefined}
                            onClick={() => handleSelectModule(module.slug)}
                          >
                            <span className="apis-module-btn-top">
                              <span className="apis-module-name">{module.title}</span>
                              {module.routes.length > 0 ? (
                                <span className="apis-module-count tabular">{routeCount}</span>
                              ) : null}
                            </span>
                            {module.summary ? (
                              <span className="apis-module-summary">{module.summary}</span>
                            ) : null}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </div>
          </Folha>
        </div>
      </MotionConfig>
    </AppShell>
  );
}
