import { useCallback, useEffect, useId, useMemo, useState, type KeyboardEvent } from 'react';
import { MotionConfig } from 'motion/react';
import { ApiError, listUsuarios } from '../api/client';
import {
  AUDITORIA_DIAS_PADRAO,
  AUDITORIA_MAX_DIAS,
  EVENTOS_AUDITORIA,
  getEventoAuditoriaLabel,
  isEventoSeguranca,
  listAberturasPottencial,
  listAuditoria,
  type AberturaPottencialItem,
  type AuditoriaItem,
} from '../api/painel';
import type { UsuarioItem } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { Numero } from '../components/comum/Numero';
import { Sanfona } from '../components/comum/Sanfona';
import { IconAlert } from '../components/Icons';
import { ProducaoErro, ProducaoVazio } from '../components/producao/ProducaoStates';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';
import { formatarData, formatarDataHora } from '../utils/documentos';
import { AuditoriaPottencialTabela } from './AuditoriaPottencialTabela';
import './AuditoriaPage.css';

type VisaoAuditoria = 'acessos' | 'pottencial';

type AuditoriaDados =
  | { visao: 'acessos'; itens: AuditoriaItem[]; temProxima: boolean }
  | { visao: 'pottencial'; itens: AberturaPottencialItem[]; temProxima: boolean };

const ATALHOS_PERIODO = [7, 30, 90] as const;

const EVENTOS_GESTAO: ReadonlySet<string> = new Set([
  'convite_criado',
  'convite_criado:gestor',
  'convite_reemitido',
  'acesso_redefinido',
  'ativado',
  'desativado',
  'mfa_resetado',
  'mfa_reset_feito',
]);

function lerVisao(search: string): VisaoAuditoria {
  return new URLSearchParams(search).get('visao') === 'pottencial' ? 'pottencial' : 'acessos';
}

function toLocalIsoDate(date: Date): string {
  const ano = date.getFullYear();
  const mes = String(date.getMonth() + 1).padStart(2, '0');
  const dia = String(date.getDate()).padStart(2, '0');
  return `${ano}-${mes}-${dia}`;
}

function getPeriodoDias(dias: number): { de: string; ate: string } {
  const hoje = new Date();
  const inicio = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate() - dias);
  return {
    de: toLocalIsoDate(inicio),
    ate: toLocalIsoDate(hoje),
  };
}

function getPeriodoPadrao(): { de: string; ate: string } {
  return getPeriodoDias(AUDITORIA_DIAS_PADRAO);
}

function validarPeriodo(de: string, ate: string): string | null {
  if (!de || !ate) {
    return null;
  }
  if (de > ate) {
    return 'A data inicial deve ser anterior ou igual à data final.';
  }
  const inicioMs = Date.parse(`${de}T00:00:00Z`);
  const fimMs = Date.parse(`${ate}T00:00:00Z`);
  if (!Number.isNaN(inicioMs) && !Number.isNaN(fimMs)) {
    const diasInclusivos = Math.round((fimMs - inicioMs) / 86_400_000) + 1;
    if (diasInclusivos > AUDITORIA_MAX_DIAS) {
      return `O período máximo de consulta é de ${AUDITORIA_MAX_DIAS} dias.`;
    }
  }
  return null;
}

function eventoBadgeClass(evento: string): string {
  if (evento === 'mfa_bloqueio' || evento === 'acesso_revogado') {
    return 'badge badge-error';
  }
  if (isEventoSeguranca(evento)) {
    return 'badge badge-warn';
  }
  if (evento === 'login_ok' || evento === 'convite_aceito' || evento === 'mfa_cadastrado') {
    return 'badge badge-success';
  }
  return 'badge badge-neutral';
}

function isCriticoOuSeguranca(evento: string): boolean {
  return evento === 'mfa_bloqueio' || evento === 'acesso_revogado' || isEventoSeguranca(evento);
}

function handleTabsKeyDown(event: KeyboardEvent<HTMLDivElement>) {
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
}

function AuditoriaSkeleton() {
  return (
    <div
      className="audit-skeleton"
      role="status"
      aria-live="polite"
      aria-label="Carregando auditoria…"
    >
      <span className="sr-only">Carregando auditoria…</span>
      <div className="skeleton-block" style={{ height: '122px', borderRadius: '20px' }} />
      <div className="skeleton-block" style={{ height: '320px', borderRadius: '20px' }} />
    </div>
  );
}

export function AuditoriaPage() {
  const { user, clearSession } = useAuth();
  const { location, navigate } = useRouter();
  const isGestor = user?.papel === 'gestor';
  const visao = lerVisao(location.search);

  const periodoPadrao = useMemo(() => getPeriodoPadrao(), []);

  const [de, setDe] = useState(periodoPadrao.de);
  const [ate, setAte] = useState(periodoPadrao.ate);
  const [evento, setEvento] = useState('');
  const [usuarioId, setUsuarioId] = useState('');
  const [paginaState, setPaginaState] = useState<{ visao: VisaoAuditoria; numero: number }>({
    visao,
    numero: 1,
  });
  const [reloadKey, setReloadKey] = useState(0);

  const [usuarios, setUsuarios] = useState<UsuarioItem[]>([]);
  const [dados, setDados] = useState<AuditoriaDados | null>(null);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [sanfonaAberta, setSanfonaAberta] = useState<string | null>(null);

  const deId = useId();
  const ateId = useId();
  const eventoId = useId();
  const usuarioSelectId = useId();
  const tabAcessosId = useId();
  const tabPottencialId = useId();
  const panelId = useId();

  const pagina = paginaState.visao === visao ? paginaState.numero : 1;
  const definirPagina = useCallback(
    (valor: number | ((atual: number) => number)) => {
      setPaginaState((prev) => {
        const atual = prev.visao === visao ? prev.numero : 1;
        const proximo = typeof valor === 'function' ? valor(atual) : valor;
        return { visao, numero: proximo };
      });
    },
    [visao],
  );

  const isForbidden = !isGestor || forbidden;
  useDocumentTitle(isForbidden ? 'Acesso restrito' : 'Auditoria');

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  // Carrega a lista de usuários apenas para o filtro (falha silenciosa não bloqueia a auditoria).
  useEffect(() => {
    if (!isGestor) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    listUsuarios(controller.signal)
      .then((list) => {
        if (!active) return;
        setUsuarios(list);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, handleUnauthorized]);

  const periodoErro = validarPeriodo(de, ate);
  const requestKey = periodoErro
    ? null
    : JSON.stringify({
        visao,
        de,
        ate,
        evento: visao === 'acessos' ? evento : '',
        usuarioId,
        pagina,
        reloadKey,
      });

  useEffect(() => {
    if (!isGestor || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    const consulta =
      visao === 'pottencial'
        ? listAberturasPottencial(
            {
              de: de || undefined,
              ate: ate || undefined,
              usuarioId: usuarioId || undefined,
              pagina,
            },
            controller.signal,
          ).then((data): AuditoriaDados => ({
            visao: 'pottencial',
            itens: data.itens,
            temProxima: data.tem_proxima,
          }))
        : listAuditoria(
            {
              de: de || undefined,
              ate: ate || undefined,
              evento: evento || undefined,
              usuarioId: usuarioId || undefined,
              pagina,
            },
            controller.signal,
          ).then((data): AuditoriaDados => ({
            visao: 'acessos',
            itens: data.itens,
            temProxima: data.tem_proxima,
          }));

    consulta
      .then((resultado) => {
        if (!active) return;
        setDados(resultado);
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
          if (error.status === 422) {
            setPageError(
              'Filtro inválido. Verifique o período (máximo de 366 dias) e os critérios selecionados.',
            );
            return;
          }
        }
        setPageError(
          visao === 'pottencial'
            ? 'Não foi possível carregar as aberturas da ficha da Pottencial.'
            : 'Não foi possível carregar os registros de auditoria.',
        );
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, requestKey, visao, de, ate, evento, usuarioId, pagina, handleUnauthorized]);

  const loading = Boolean(isGestor && requestKey && settledKey !== requestKey);
  const dadosVisao = !loading && dados?.visao === visao ? dados : null;

  const usuariosById = useMemo(() => {
    const map = new Map<string, UsuarioItem>();
    for (const u of usuarios) {
      map.set(u.id, u);
    }
    return map;
  }, [usuarios]);

  const hasActiveFilters =
    de !== periodoPadrao.de ||
    ate !== periodoPadrao.ate ||
    usuarioId !== '' ||
    (visao === 'acessos' && evento !== '');

  const aplicarAtalhoPeriodo = useCallback(
    (dias: number) => {
      const faixa = getPeriodoDias(dias);
      setDe(faixa.de);
      setAte(faixa.ate);
      definirPagina(1);
    },
    [definirPagina],
  );

  const clearFilters = useCallback(() => {
    setDe(periodoPadrao.de);
    setAte(periodoPadrao.ate);
    setEvento('');
    setUsuarioId('');
    definirPagina(1);
    setPageError(null);
  }, [periodoPadrao, definirPagina]);

  const trocarVisao = useCallback(
    (proxima: VisaoAuditoria) => {
      if (proxima === visao) return;
      const params = new URLSearchParams(location.search);
      if (proxima === 'pottencial') {
        params.set('visao', 'pottencial');
      } else {
        params.delete('visao');
      }
      const qs = params.toString();
      setPaginaState({ visao: proxima, numero: 1 });
      setPageError(null);
      setDados(null);
      setSettledKey(null);
      navigate(qs ? `${location.pathname}?${qs}` : location.pathname, {
        replace: true,
        state: location.state,
      });
    },
    [visao, location.pathname, location.search, location.state, navigate],
  );

  const resumoAcessos = useMemo(() => {
    if (dadosVisao?.visao !== 'acessos') return null;
    let seguranca = 0;
    let gestao = 0;
    let normais = 0;
    for (const item of dadosVisao.itens) {
      if (isCriticoOuSeguranca(item.evento)) seguranca += 1;
      else if (EVENTOS_GESTAO.has(item.evento)) gestao += 1;
      else normais += 1;
    }
    return { seguranca, gestao, normais };
  }, [dadosVisao]);

  const resumoPottencial = useMemo(() => {
    if (dadosVisao?.visao !== 'pottencial') return null;
    const pessoas = new Set<string>();
    const corretoras = new Set<string>();
    let semVinculo = 0;
    for (const item of dadosVisao.itens) {
      if (item.usuario_id) pessoas.add(item.usuario_id);
      if (item.pedido_id) corretoras.add(item.pedido_id);
      if (!item.usuario_nome || !item.razao_social) semVinculo += 1;
    }
    return {
      pessoas: pessoas.size,
      corretoras: corretoras.size,
      semVinculo,
    };
  }, [dadosVisao]);

  if (isForbidden) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card" aria-labelledby="acesso-restrito-heading">
          <h1 id="acesso-restrito-heading" className="page-title">
            Acesso restrito
          </h1>
          <p className="surface-card-desc">
            Você não tem permissão para acessar a auditoria. Esta área é exclusiva para perfis de
            gestor da Schmid Corretora.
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

  const totalItens = dadosVisao?.itens.length ?? 0;
  const temProxima = dadosVisao?.temProxima ?? false;
  const periodoTexto = de && ate ? `${formatarData(de)} a ${formatarData(ate)}` : 'Período filtrado';

  return (
    <AppShell sectionTitle="Auditoria" wide>
      <MotionConfig reducedMotion="user">
        <div className="audit-pagina">
          <div className="page-header">
            <div>
              <h1 className="page-title">Auditoria</h1>
              <p className="page-desc">
                {visao === 'pottencial'
                  ? 'Registro somente leitura de quem abriu a ficha da Pottencial em cada pedido.'
                  : 'Histórico somente leitura de acessos, convites e alterações de segurança.'}
              </p>
            </div>
          </div>

          <div
            className="tabs-list audit-tabs"
            role="tablist"
            aria-label="Visões da auditoria"
            onKeyDown={handleTabsKeyDown}
          >
            <button
              id={tabAcessosId}
              type="button"
              role="tab"
              className="tab-btn"
              aria-selected={visao === 'acessos'}
              tabIndex={visao === 'acessos' ? 0 : -1}
              aria-controls={panelId}
              onClick={() => trocarVisao('acessos')}
            >
              Acessos e segurança
            </button>
            <button
              id={tabPottencialId}
              type="button"
              role="tab"
              className="tab-btn"
              aria-selected={visao === 'pottencial'}
              tabIndex={visao === 'pottencial' ? 0 : -1}
              aria-controls={panelId}
              onClick={() => trocarVisao('pottencial')}
            >
              Fichas da Pottencial
            </button>
          </div>

          <div
            id={panelId}
            role="tabpanel"
            aria-labelledby={visao === 'pottencial' ? tabPottencialId : tabAcessosId}
          >
            <section className="audit-filtros-card" aria-label="Filtros de auditoria">
              <div className="audit-filtros-topo">
                <div className="audit-presets" role="group" aria-label="Atalhos de período">
                  <span className="audit-presets-rotulo">Período rápido</span>
                  {ATALHOS_PERIODO.map((dias) => {
                    const faixa = getPeriodoDias(dias);
                    const ativo = de === faixa.de && ate === faixa.ate;
                    return (
                      <button
                        key={dias}
                        type="button"
                        className="audit-preset-btn"
                        aria-pressed={ativo}
                        onClick={() => aplicarAtalhoPeriodo(dias)}
                      >
                        {dias} dias
                      </button>
                    );
                  })}
                </div>
                {hasActiveFilters ? (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
                    Limpar filtros
                  </button>
                ) : null}
              </div>

              <div
                className={
                  visao === 'acessos' ? 'audit-filtros-grade' : 'audit-filtros-grade sem-evento'
                }
              >
                <div className="audit-filtro-campo">
                  <label htmlFor={deId} className="field-label">
                    De
                  </label>
                  <input
                    id={deId}
                    type="date"
                    className="input"
                    value={de}
                    onChange={(e) => {
                      setDe(e.target.value);
                      definirPagina(1);
                    }}
                  />
                </div>

                <div className="audit-filtro-campo">
                  <label htmlFor={ateId} className="field-label">
                    Até
                  </label>
                  <input
                    id={ateId}
                    type="date"
                    className="input"
                    value={ate}
                    onChange={(e) => {
                      setAte(e.target.value);
                      definirPagina(1);
                    }}
                  />
                </div>

                {visao === 'acessos' ? (
                  <div className="audit-filtro-campo audit-filtro-select">
                    <label htmlFor={eventoId} className="field-label">
                      Evento
                    </label>
                    <select
                      id={eventoId}
                      className="select"
                      value={evento}
                      onChange={(e) => {
                        setEvento(e.target.value);
                        definirPagina(1);
                      }}
                    >
                      <option value="">Todos os eventos</option>
                      {EVENTOS_AUDITORIA.map((ev) => (
                        <option key={ev} value={ev}>
                          {getEventoAuditoriaLabel(ev)}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                <div className="audit-filtro-campo audit-filtro-select">
                  <label htmlFor={usuarioSelectId} className="field-label">
                    Usuário
                  </label>
                  <select
                    id={usuarioSelectId}
                    className="select"
                    value={usuarioId}
                    onChange={(e) => {
                      setUsuarioId(e.target.value);
                      definirPagina(1);
                    }}
                  >
                    <option value="">Todos os usuários</option>
                    {usuarios.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.nome}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </section>

            {periodoErro ? (
              <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
                {IconAlert}
                <span>{periodoErro}</span>
              </div>
            ) : null}

            {pageError ? (
              <ProducaoErro
                mensagem={pageError}
                onRetry={() => {
                  setPageError(null);
                  setReloadKey((prev) => prev + 1);
                }}
              />
            ) : null}

            {loading ? (
              <AuditoriaSkeleton />
            ) : !periodoErro && !pageError && dadosVisao && totalItens === 0 ? (
              <ProducaoVazio
                titulo={
                  visao === 'pottencial' ? 'Nenhuma abertura encontrada' : 'Nenhum evento encontrado'
                }
                descricao={
                  visao === 'pottencial'
                    ? hasActiveFilters
                      ? 'Nenhuma abertura da ficha da Pottencial corresponde aos filtros aplicados.'
                      : 'Não há aberturas da ficha da Pottencial registradas nos últimos 30 dias.'
                    : hasActiveFilters
                      ? 'Nenhum registro de auditoria corresponde aos filtros aplicados.'
                      : 'Não há eventos de auditoria registrados nos últimos 30 dias.'
                }
                acaoExtra={
                  hasActiveFilters ? { label: 'Limpar filtros', onClick: clearFilters } : undefined
                }
              />
            ) : !periodoErro && !pageError && dadosVisao && totalItens > 0 ? (
              <>
                <section className="audit-resumo" aria-label="Resumo desta página">
                  <div className="audit-resumo-principal">
                    <span className="audit-resumo-rotulo">
                      {visao === 'pottencial' ? 'Aberturas nesta página' : 'Registros nesta página'}
                    </span>
                    <div className="audit-resumo-numero">
                      <Numero texto={String(totalItens)} />
                    </div>
                    <span className="audit-resumo-meta">
                      Página {pagina} · {periodoTexto}
                      {temProxima ? ' · há mais páginas' : ''}
                    </span>
                  </div>

                  {resumoAcessos ? (
                    <div className="audit-resumo-detalhe">
                      <p className="audit-resumo-meta">Contagem só dos registros nesta página.</p>
                      <dl className="audit-metricas">
                        <div className="audit-metrica">
                          <dt>
                            <span className="audit-ponto-cor ruim" aria-hidden="true" />
                            Alertas de segurança
                          </dt>
                          <dd className={resumoAcessos.seguranca > 0 ? 'alerta' : undefined}>
                            {resumoAcessos.seguranca}
                          </dd>
                        </div>
                        <div className="audit-metrica">
                          <dt>
                            <span className="audit-ponto-cor espera" aria-hidden="true" />
                            Gestão de contas
                          </dt>
                          <dd>{resumoAcessos.gestao}</dd>
                        </div>
                        <div className="audit-metrica">
                          <dt>
                            <span className="audit-ponto-cor ok" aria-hidden="true" />
                            Acessos e 2FA
                          </dt>
                          <dd>{resumoAcessos.normais}</dd>
                        </div>
                      </dl>
                      <div className="audit-barra-prop" aria-hidden="true">
                        {resumoAcessos.seguranca > 0 ? (
                          <span
                            className="audit-barra-seg ruim"
                            style={{ flex: resumoAcessos.seguranca }}
                          />
                        ) : null}
                        {resumoAcessos.gestao > 0 ? (
                          <span
                            className="audit-barra-seg espera"
                            style={{ flex: resumoAcessos.gestao }}
                          />
                        ) : null}
                        {resumoAcessos.normais > 0 ? (
                          <span
                            className="audit-barra-seg ok"
                            style={{ flex: resumoAcessos.normais }}
                          />
                        ) : null}
                      </div>
                    </div>
                  ) : resumoPottencial ? (
                    <div className="audit-resumo-detalhe">
                      <p className="audit-resumo-meta">Contagem só das aberturas nesta página.</p>
                      <dl className="audit-metricas">
                        <div className="audit-metrica">
                          <dt>Pessoas distintas</dt>
                          <dd>{resumoPottencial.pessoas}</dd>
                        </div>
                        <div className="audit-metrica">
                          <dt>Corretoras distintas</dt>
                          <dd>{resumoPottencial.corretoras}</dd>
                        </div>
                        <div className="audit-metrica">
                          <dt>Sem vínculo atual</dt>
                          <dd className={resumoPottencial.semVinculo > 0 ? 'atencao' : 'suave'}>
                            {resumoPottencial.semVinculo > 0
                              ? resumoPottencial.semVinculo
                              : 'Todos identificados'}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  ) : null}
                </section>

                <div className="audit-tabela-caixa">
                  {dadosVisao.visao === 'pottencial' ? (
                    <AuditoriaPottencialTabela itens={dadosVisao.itens} />
                  ) : (
                    <div className="table-scroll">
                      <table className="data-table">
                        <caption className="sr-only">Registros de auditoria de autenticação</caption>
                        <thead>
                          <tr>
                            <th scope="col">Data e hora</th>
                            <th scope="col">Evento</th>
                            <th scope="col">Ator</th>
                            <th scope="col">Alvo</th>
                            <th scope="col">E-mail mascarado</th>
                            <th scope="col">IP truncado</th>
                          </tr>
                        </thead>
                        <tbody>
                          {dadosVisao.itens.map((item, idx) => {
                            const usuarioAtor = item.ator_usuario_id
                              ? usuariosById.get(item.ator_usuario_id)
                              : undefined;
                            const atorTexto =
                              item.ator_email_mascarado ??
                              (item.ator_usuario_id ? item.ator_usuario_id.slice(0, 8) : '—');
                            const usuarioAlvo = item.usuario_id
                              ? usuariosById.get(item.usuario_id)
                              : undefined;
                            const alvoTexto = usuarioAlvo
                              ? usuarioAlvo.nome
                              : item.usuario_id
                                ? item.usuario_id.slice(0, 8)
                                : '—';

                            return (
                              <tr
                                key={`${item.em}-${item.evento}-${item.usuario_id ?? 'none'}-${idx}`}
                              >
                                <td className="tabular" data-rotulo="Data e hora">
                                  {formatarDataHora(item.em)}
                                </td>
                                <td className="audit-cel-topo" data-rotulo="Evento">
                                  <span
                                    className={eventoBadgeClass(item.evento)}
                                    title={item.evento}
                                  >
                                    {getEventoAuditoriaLabel(item.evento)}
                                  </span>
                                </td>
                                <td className="mono" data-rotulo="Ator">
                                  <span className="audit-ator-cel">
                                    <span>{atorTexto}</span>
                                    {usuarioAtor ? (
                                      <span className="audit-sub">{usuarioAtor.nome}</span>
                                    ) : null}
                                  </span>
                                </td>
                                <td data-rotulo="Alvo">{alvoTexto}</td>
                                <td className="mono" data-rotulo="E-mail mascarado">
                                  {item.email_mascarado ?? '—'}
                                </td>
                                <td className="mono" data-rotulo="IP truncado">
                                  {item.ip_truncado ?? '—'}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <div
                    className="pagination-bar audit-pagination"
                    aria-label="Paginação da auditoria"
                  >
                    <span className="tabular">
                      {totalItens} {totalItens === 1 ? 'registro' : 'registros'} nesta página
                    </span>
                    <div className="pagination-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={pagina <= 1 || loading}
                        onClick={() => definirPagina((prev) => Math.max(1, prev - 1))}
                      >
                        Anterior
                      </button>
                      <span className="tabular">Página {pagina}</span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={!temProxima || loading}
                        onClick={() => definirPagina((prev) => prev + 1)}
                      >
                        Próxima
                      </button>
                    </div>
                  </div>
                </div>
              </>
            ) : null}

            <Sanfona
              aberto={sanfonaAberta}
              onAbrir={setSanfonaAberta}
              itens={[
                {
                  id: 'regras-auditoria',
                  estado: 'fora',
                  titulo: 'Regras desta auditoria e proteção de dados',
                  conteudo: (
                    <ul className="audit-regras">
                      <li>
                        Consulta somente leitura: os registros são gravados automaticamente pelo
                        servidor e não podem ser editados ou apagados pela tela.
                      </li>
                      <li>
                        Privacidade: e-mails aparecem mascarados e endereços IP ficam truncados em
                        bloco /24. Na aba da Pottencial, só ficam quem abriu e a corretora do pedido.
                      </li>
                      <li>
                        Janela de busca: últimos 30 dias por padrão, limite de 366 dias por consulta e
                        até 50 registros por página.
                      </li>
                    </ul>
                  ),
                },
              ]}
            />
          </div>
        </div>
      </MotionConfig>
    </AppShell>
  );
}
