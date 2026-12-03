import { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { ApiError, listUsuarios } from '../api/client';
import {
  AUDITORIA_DIAS_PADRAO,
  AUDITORIA_MAX_DIAS,
  EVENTOS_AUDITORIA,
  getEventoAuditoriaLabel,
  isEventoSeguranca,
  listAuditoria,
  type AuditoriaItem,
} from '../api/painel';
import type { UsuarioItem } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { IconAlert } from '../components/Icons';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../components/producao/ProducaoStates';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link, useRouter } from '../router';
import { formatarDataHora } from '../utils/documentos';

function toLocalIsoDate(date: Date): string {
  const ano = date.getFullYear();
  const mes = String(date.getMonth() + 1).padStart(2, '0');
  const dia = String(date.getDate()).padStart(2, '0');
  return `${ano}-${mes}-${dia}`;
}

function getPeriodoPadrao(): { de: string; ate: string } {
  const hoje = new Date();
  const inicio = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate() - AUDITORIA_DIAS_PADRAO);
  return {
    de: toLocalIsoDate(inicio),
    ate: toLocalIsoDate(hoje),
  };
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

export function AuditoriaPage() {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = user?.papel === 'gestor';

  const periodoPadrao = useMemo(() => getPeriodoPadrao(), []);

  const [de, setDe] = useState(periodoPadrao.de);
  const [ate, setAte] = useState(periodoPadrao.ate);
  const [evento, setEvento] = useState('');
  const [usuarioId, setUsuarioId] = useState('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [usuarios, setUsuarios] = useState<UsuarioItem[]>([]);
  const [itens, setItens] = useState<AuditoriaItem[]>([]);
  const [temProxima, setTemProxima] = useState(false);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);

  const deId = useId();
  const ateId = useId();
  const eventoId = useId();
  const usuarioSelectId = useId();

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
    : JSON.stringify({ de, ate, evento, usuarioId, pagina, reloadKey });

  useEffect(() => {
    if (!isGestor || !requestKey) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    listAuditoria(
      {
        de: de || undefined,
        ate: ate || undefined,
        evento: evento || undefined,
        usuarioId: usuarioId || undefined,
        pagina,
      },
      controller.signal,
    )
      .then((data) => {
        if (!active) return;
        setItens(data.itens);
        setTemProxima(data.tem_proxima);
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
        setPageError('Não foi possível carregar os registros de auditoria.');
      })
      .finally(() => {
        if (!active) return;
        setSettledKey(requestKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, requestKey, de, ate, evento, usuarioId, pagina, handleUnauthorized]);

  const loading = Boolean(isGestor && requestKey && settledKey !== requestKey);

  const usuariosById = useMemo(() => {
    const map = new Map<string, UsuarioItem>();
    for (const u of usuarios) {
      map.set(u.id, u);
    }
    return map;
  }, [usuarios]);

  const hasActiveFilters =
    de !== periodoPadrao.de || ate !== periodoPadrao.ate || evento !== '' || usuarioId !== '';

  const clearFilters = useCallback(() => {
    setDe(periodoPadrao.de);
    setAte(periodoPadrao.ate);
    setEvento('');
    setUsuarioId('');
    setPagina(1);
    setPageError(null);
  }, [periodoPadrao]);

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

  return (
    <AppShell sectionTitle="Auditoria" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Auditoria</h1>
          <p className="page-desc">
            Histórico somente leitura de acessos, convites e alterações de segurança.
          </p>
        </div>
      </div>

      <section className="audit-filters" aria-label="Filtros de auditoria">
        <div className="audit-filter-field">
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
              setPagina(1);
            }}
          />
        </div>

        <div className="audit-filter-field">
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
              setPagina(1);
            }}
          />
        </div>

        <div className="audit-filter-field audit-filter-select">
          <label htmlFor={eventoId} className="field-label">
            Evento
          </label>
          <select
            id={eventoId}
            className="select"
            value={evento}
            onChange={(e) => {
              setEvento(e.target.value);
              setPagina(1);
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

        <div className="audit-filter-field audit-filter-select">
          <label htmlFor={usuarioSelectId} className="field-label">
            Usuário
          </label>
          <select
            id={usuarioSelectId}
            className="select"
            value={usuarioId}
            onChange={(e) => {
              setUsuarioId(e.target.value);
              setPagina(1);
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

        {hasActiveFilters ? (
          <div className="audit-filter-actions">
            <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>
              Limpar filtros
            </button>
          </div>
        ) : null}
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
        <ProducaoSkeleton label="Carregando auditoria…" />
      ) : !periodoErro && !pageError && itens.length === 0 ? (
        <ProducaoVazio
          titulo="Nenhum evento encontrado"
          descricao={
            hasActiveFilters
              ? 'Nenhum registro de auditoria corresponde aos filtros aplicados.'
              : 'Não há eventos de auditoria registrados nos últimos 30 dias.'
          }
          acaoExtra={
            hasActiveFilters ? { label: 'Limpar filtros', onClick: clearFilters } : undefined
          }
        />
      ) : !periodoErro && itens.length > 0 ? (
        <div className="table-wrap">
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
                {itens.map((item, idx) => {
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
                    <tr key={`${item.em}-${item.evento}-${item.usuario_id ?? 'none'}-${idx}`}>
                      <td className="tabular">{formatarDataHora(item.em)}</td>
                      <td>
                        <span className={eventoBadgeClass(item.evento)} title={item.evento}>
                          {getEventoAuditoriaLabel(item.evento)}
                        </span>
                      </td>
                      <td className="mono">{atorTexto}</td>
                      <td>{alvoTexto}</td>
                      <td className="mono">{item.email_mascarado ?? '—'}</td>
                      <td className="mono">{item.ip_truncado ?? '—'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="pagination-bar" aria-label="Paginação da auditoria">
            <span className="tabular">
              {itens.length} {itens.length === 1 ? 'registro' : 'registros'} nesta página
            </span>
            <div className="pagination-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={pagina <= 1 || loading}
                onClick={() => setPagina((prev) => Math.max(1, prev - 1))}
              >
                Anterior
              </button>
              <span className="tabular">Página {pagina}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!temProxima || loading}
                onClick={() => setPagina((prev) => prev + 1)}
              >
                Próxima
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
