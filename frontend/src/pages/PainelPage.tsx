import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError } from '../api/client';
import {
  getPainelAcessosPorDia,
  getPainelResumo,
  getPainelUltimoAcesso,
  type DiasPainel,
  type PainelAcessosDia,
  type PainelResumo,
  type PainelUltimoAcessoItem,
} from '../api/painel';
import { PAPEL_LABEL } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { EChart } from '../components/producao/EChart';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../components/producao/ProducaoStates';
import {
  buildAxisStyle,
  buildTooltipStyle,
  getChartPalette,
} from '../components/producao/chartTheme';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useTheme } from '../hooks/useTheme';
import { Link, useRouter } from '../router';
import { formatarData, formatarDataHora } from '../utils/documentos';
import { formatarInteiro } from '../utils/producaoFormat';

function formatarDiaCurto(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate);
  if (match) {
    return `${match[3]}/${match[2]}`;
  }
  return isoDate;
}

export function PainelPage() {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const { theme } = useTheme();
  const isGestor = user?.papel === 'gestor';

  const [dias, setDias] = useState<DiasPainel>(30);
  const [reloadKey, setReloadKey] = useState(0);
  const [forbidden, setForbidden] = useState(false);

  const [resumo, setResumo] = useState<PainelResumo | null>(null);
  const [acessosPorDia, setAcessosPorDia] = useState<PainelAcessosDia[]>([]);
  const [ultimoAcesso, setUltimoAcesso] = useState<PainelUltimoAcessoItem[]>([]);

  const [settledPeriodoKey, setSettledPeriodoKey] = useState<string | null>(null);
  const [settledUltimoKey, setSettledUltimoKey] = useState<number | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  const isForbidden = !isGestor || forbidden;
  useDocumentTitle(isForbidden ? 'Acesso restrito' : 'Painel');

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const periodoKey = `${dias}:${reloadKey}`;

  useEffect(() => {
    if (!isGestor) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    Promise.all([
      getPainelResumo(dias, controller.signal),
      getPainelAcessosPorDia(dias, controller.signal),
    ])
      .then(([resumoData, acessosData]) => {
        if (!active) return;
        setResumo(resumoData);
        setAcessosPorDia(acessosData);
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
        }
        setPageError('Não foi possível carregar os indicadores do painel.');
      })
      .finally(() => {
        if (!active) return;
        setSettledPeriodoKey(periodoKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, dias, periodoKey, handleUnauthorized]);

  useEffect(() => {
    if (!isGestor) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getPainelUltimoAcesso(controller.signal)
      .then((itens) => {
        if (!active) return;
        setUltimoAcesso(itens);
        setForbidden(false);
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
        }
        setPageError((prev) => prev ?? 'Não foi possível carregar o último acesso dos usuários.');
      })
      .finally(() => {
        if (!active) return;
        setSettledUltimoKey(reloadKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isGestor, reloadKey, handleUnauthorized]);

  const loadingPeriodo = settledPeriodoKey !== periodoKey;
  const loadingUltimo = settledUltimoKey !== reloadKey;
  const loadingInicial = (loadingPeriodo && resumo === null) || (loadingUltimo && resumo === null);

  const acessosOption = useMemo<EChartsCoreOption>(() => {
    void theme;
    const palette = getChartPalette();
    const axis = buildAxisStyle(palette);

    return {
      animationDuration: 250,
      grid: { left: 12, right: 16, top: 16, bottom: 8, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        formatter: (params: unknown) => {
          const lista = Array.isArray(params) ? params : [params];
          const primeiro = lista[0] as { dataIndex?: number; value?: number } | undefined;
          const idx = primeiro?.dataIndex ?? -1;
          const ponto = idx >= 0 ? acessosPorDia[idx] : undefined;
          const qtd = ponto?.acessos ?? primeiro?.value ?? 0;
          const diaLabel = ponto ? formatarData(ponto.dia) : '';
          const sufixo = qtd === 1 ? 'acesso' : 'acessos';
          return `${diaLabel}<br/><strong>${formatarInteiro(qtd)} ${sufixo}</strong>`;
        },
      },
      xAxis: {
        type: 'category',
        data: acessosPorDia.map((ponto) => formatarDiaCurto(ponto.dia)),
        ...axis,
      },
      yAxis: {
        type: 'value',
        minInterval: 1,
        ...axis,
      },
      series: [
        {
          name: 'Acessos',
          type: 'bar',
          barMaxWidth: 28,
          data: acessosPorDia.map((ponto) => ponto.acessos),
          itemStyle: {
            color: palette.gold,
            borderRadius: [4, 4, 0, 0],
          },
        },
      ],
    };
  }, [theme, acessosPorDia]);

  if (isForbidden) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card" aria-labelledby="acesso-restrito-heading">
          <h1 id="acesso-restrito-heading" className="page-title">
            Acesso restrito
          </h1>
          <p className="surface-card-desc">
            Você não tem permissão para acessar o painel do gestor. Esta área é exclusiva para
            perfis de gestor da Schmid Corretora.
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
    <AppShell sectionTitle="Painel" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Painel</h1>
          <p className="page-desc">
            Acessos da equipe, convites e eventos de segurança nos últimos {dias} dias.
          </p>
        </div>

        <div className="seg-control" role="group" aria-label="Período do painel">
          <button
            type="button"
            className="seg-btn"
            aria-pressed={dias === 7}
            onClick={() => setDias(7)}
          >
            7 dias
          </button>
          <button
            type="button"
            className="seg-btn"
            aria-pressed={dias === 30}
            onClick={() => setDias(30)}
          >
            30 dias
          </button>
        </div>
      </div>

      {pageError ? (
        <ProducaoErro
          mensagem={pageError}
          onRetry={() => {
            setPageError(null);
            setReloadKey((prev) => prev + 1);
          }}
        />
      ) : null}

      {loadingInicial ? (
        <ProducaoSkeleton label="Carregando painel…" />
      ) : resumo ? (
        <>
          <section className="kpi-grid-5" aria-label="Indicadores do painel">
            <article className="kpi-card kpi-hero">
              <div className="kpi-label">
                <span>Acessos</span>
              </div>
              <div className="kpi-value">{formatarInteiro(resumo.acessos)}</div>
              <div className="kpi-sub">Últimos {dias} dias · logins realizados</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Usuários ativos</span>
              </div>
              <div className="kpi-value">{formatarInteiro(resumo.usuarios_ativos)}</div>
              <div className="kpi-sub">Contas com acesso ativo</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Convites pendentes</span>
              </div>
              <div className="kpi-value">{formatarInteiro(resumo.convites_pendentes)}</div>
              <div className="kpi-sub">Aguardando aceite</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Convites criados</span>
              </div>
              <div className="kpi-value">{formatarInteiro(resumo.convites_criados)}</div>
              <div className="kpi-sub">Últimos {dias} dias</div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">
                <span>Eventos de segurança</span>
              </div>
              <div className={resumo.eventos_seguranca > 0 ? 'kpi-value val-down' : 'kpi-value'}>
                {formatarInteiro(resumo.eventos_seguranca)}
              </div>
              <div className="kpi-sub">Últimos {dias} dias · 2FA, papéis e revogações</div>
            </article>
          </section>

          <section className="chart-card" style={{ marginBottom: '16px' }}>
            <div className="chart-card-head">
              <div>
                <h2 className="chart-card-title">Acessos por dia</h2>
                <p className="chart-card-sub">
                  Contagem diária de logins nos últimos {dias} dias
                </p>
              </div>
              {loadingPeriodo ? (
                <span className="kpi-sub" role="status" aria-live="polite">
                  Atualizando…
                </span>
              ) : null}
            </div>

            {acessosPorDia.length === 0 ? (
              <ProducaoVazio
                titulo="Sem acessos no período"
                descricao={`Nenhum login registrado nos últimos ${dias} dias.`}
              />
            ) : (
              <EChart
                option={acessosOption}
                ariaLabel={`Gráfico de acessos por dia nos últimos ${dias} dias`}
                height={260}
              />
            )}
          </section>

          <section className="table-wrap" aria-labelledby="ultimo-acesso-heading">
            <div
              className="chart-card-head"
              style={{ padding: '16px 18px 12px', borderBottom: '1px solid var(--border-subtle)' }}
            >
              <div>
                <h2 id="ultimo-acesso-heading" className="chart-card-title">
                  Último acesso
                </h2>
                <p className="chart-card-sub">
                  Data e hora do acesso mais recente de cada usuário cadastrado
                </p>
              </div>
            </div>

            {loadingUltimo && ultimoAcesso.length === 0 ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando último acesso…</p>
              </div>
            ) : ultimoAcesso.length === 0 ? (
              <div className="empty-state">
                <p className="empty-desc">Nenhum usuário encontrado.</p>
              </div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <caption className="sr-only">Último acesso de cada usuário</caption>
                  <thead>
                    <tr>
                      <th scope="col">Nome</th>
                      <th scope="col">E-mail</th>
                      <th scope="col">Papel</th>
                      <th scope="col">Último acesso</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ultimoAcesso.map((item) => (
                      <tr key={item.usuario_id}>
                        <td>{item.nome}</td>
                        <td className="mono">{item.email}</td>
                        <td>
                          <span className="badge badge-neutral">
                            {PAPEL_LABEL[item.papel] ?? item.papel}
                          </span>
                        </td>
                        <td className="tabular">
                          {item.ultimo_acesso_em
                            ? formatarDataHora(item.ultimo_acesso_em)
                            : 'Nunca acessou'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </AppShell>
  );
}
