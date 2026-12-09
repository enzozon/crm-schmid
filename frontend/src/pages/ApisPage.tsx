import { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { podeGerirCarteira } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { IconClose, IconLink, IconSearch } from '../components/Icons';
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

  const handleSelectModule = useCallback(
    (moduleSlug: string) => {
      setManualModuleSlug(moduleSlug);
      setBrowserHash(`#/apis/${moduleSlug}`);
      navigate(`/apis#/apis/${moduleSlug}`);
    },
    [navigate],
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

  if (!canViewApis) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card" aria-labelledby="acesso-restrito-heading">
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
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="APIs" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Documentação das APIs</h1>
          <p className="page-desc">
            Referência completa dos contratos HTTP, parâmetros, exemplos e schemas OpenAPI ({totalRoutesCount}{' '}
            {totalRoutesCount === 1 ? 'operação' : 'operações'}).
          </p>
        </div>
      </div>

      <div className="apis-layout">
        <aside className="apis-sidebar" aria-label="Módulos e rotas da API">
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

          <div className="apis-nav-section">
            <div className="apis-nav-heading">
              <span>Módulos</span>
              <span className="tabular">{filteredModules.length}</span>
            </div>
            {filteredModules.length === 0 ? (
              <p className="field-hint" role="status">
                Nenhum módulo ou rota encontrado para “{searchQuery}”.
              </p>
            ) : (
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
            )}
          </div>

          {activeModule && visibleRoutes.length > 0 ? (
            <>
              <div className="apis-route-nav-divider" aria-hidden="true" />
              <div className="apis-nav-section">
                <div className="apis-nav-heading">
                  <span>Rotas · {activeModule.title}</span>
                  <span className="tabular">{visibleRoutes.length}</span>
                </div>
                <ul className="apis-route-list" aria-label={`Rotas de ${activeModule.title}`}>
                  {visibleRoutes.map((route) => {
                    const isCurrentRoute =
                      anchor.moduleSlug === activeModule.slug && anchor.routeSlug === route.slug;
                    return (
                      <li key={`${route.method}-${route.path}`}>
                        <Link
                          to={route.anchorHref}
                          className={
                            isCurrentRoute ? 'apis-route-link active' : 'apis-route-link'
                          }
                          onClick={() => setBrowserHash(`#/apis/${activeModule.slug}/${route.slug}`)}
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
            </>
          ) : null}
        </aside>

        <div className="apis-content">
          {!activeModule ? (
            <section className="surface-card empty-state" aria-label="Sem resultados">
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
                      {visibleRoutes.length}{' '}
                      {visibleRoutes.length === 1 ? 'rota' : 'rotas'}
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
                <section className="apis-doc-card" aria-label={`Introdução de ${activeModule.title}`}>
                  <MarkdownView
                    markdown={activeModule.introMarkdown}
                    onSelectModule={handleSelectModule}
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
                        onClick={() => setBrowserHash(`#/apis/${activeModule.slug}/${route.slug}`)}
                        aria-label={`Âncora para ${route.method} ${route.path}`}
                      >
                        {IconLink}
                        <span>#{`/apis/${activeModule.slug}/${route.slug}`}</span>
                      </Link>
                    </div>

                    <MarkdownView
                      markdown={route.bodyMarkdown}
                      onSelectModule={handleSelectModule}
                    />

                    <RouteSchemaPanel
                      schemaInfo={schemaInfo}
                      method={route.method}
                      path={route.path}
                    />
                  </article>
                );
              })}

              {!searchQuery.trim() && activeModule.outroMarkdown ? (
                <section
                  className="apis-doc-card"
                  aria-label={`Modelos e regras de ${activeModule.title}`}
                >
                  <MarkdownView
                    markdown={activeModule.outroMarkdown}
                    onSelectModule={handleSelectModule}
                  />
                </section>
              ) : null}
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}
