import { useCallback, useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import {
  getReferenciasProducao,
  getVisaoGeralProducao,
  type ReferenciasProducao,
  type VisaoGeralProducao,
} from '../../api/producao';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  formatarCompetencia,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
  podeVerEzze,
  podeVerMapfre,
  podeVerSuhai,
  podeVerYouse,
} from '../../utils/producaoFormat';
import { lerConfiguracao, reais } from '../metas/api';

type ConsultaJustos = components['schemas']['ConsultaJustos'];
type TitularJustos = components['schemas']['TitularJustos'];

type CardStatus = 'loading' | 'ok' | 'empty' | 'forbidden' | 'error';

interface BradescoCardState {
  status: CardStatus;
  referencias: ReferenciasProducao | null;
  visaoMes: VisaoGeralProducao | null;
  visaoAno: VisaoGeralProducao | null;
  errorMsg: string | null;
}

interface JustosCardData {
  mesCents: number | null;
  anoCents: number | null;
  mesRef: string | null;
  anoRef: string | null;
  atualizadoTexto: string;
  badgeText: string;
  badgeClass: string;
}

interface JustosCardState {
  status: CardStatus;
  data: JustosCardData | null;
  errorMsg: string | null;
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

function escolherConsultaJustos(consultas: ConsultaJustos[]): ConsultaJustos | null {
  const comVigente = consultas
    .filter((c) => c.vigente !== null)
    .sort((a, b) =>
      (b.vigente?.pacote.generated_at ?? '').localeCompare(a.vigente?.pacote.generated_at ?? ''),
    );
  if (comVigente[0]) {
    return comVigente[0];
  }

  const comOficial = consultas
    .filter((c) => c.oficial.length > 0)
    .sort((a, b) => {
      const corteB = b.oficial[b.oficial.length - 1]?.corte ?? '';
      const corteA = a.oficial[a.oficial.length - 1]?.corte ?? '';
      return corteB.localeCompare(corteA);
    });
  if (comOficial[0]) {
    return comOficial[0];
  }

  return consultas[0] ?? null;
}

function resumirJustos(consulta: ConsultaJustos | null): JustosCardData | null {
  if (!consulta) {
    return null;
  }

  if (consulta.vigente) {
    const p = consulta.vigente.pacote;
    if (p.months.length === 0) {
      return null;
    }

    const anoRef = p.end.slice(0, 4);
    const mesRef = p.end.slice(0, 7);
    const mesesDoAno = p.months.filter((m) => m.month.startsWith(anoRef));
    const serieAno = mesesDoAno.length > 0 ? mesesDoAno : p.months;
    const anoCents = serieAno.reduce((acc, m) => acc + m.premium_cents + m.adjustment_cents, 0);
    const mesItem = serieAno.find((m) => m.month.startsWith(mesRef)) ?? serieAno[serieAno.length - 1] ?? null;
    const mesCents = mesItem ? mesItem.premium_cents + mesItem.adjustment_cents : null;

    const { competencias_publicadas: publicadas, competencias_pendentes: pendentes } =
      consulta.vigente;
    const publicadaTotal = publicadas.length > 0 && pendentes.length === 0;
    const badgeText = publicadaTotal
      ? 'Publicada'
      : publicadas.length > 0
        ? 'Publicada em parte'
        : 'Em conferência';
    const badgeClass = publicadaTotal ? 'badge badge-success' : 'badge badge-warn';

    return {
      mesCents,
      anoCents,
      mesRef: mesItem ? mesItem.month : p.end,
      anoRef,
      atualizadoTexto: `Última atualização: ${formatarDataHora(p.generated_at)} (corte ${formatarData(p.end)})`,
      badgeText,
      badgeClass,
    };
  }

  if (consulta.oficial.length > 0) {
    const ordenadas = [...consulta.oficial].sort((a, b) => a.corte.localeCompare(b.corte));
    const ultima = ordenadas[ordenadas.length - 1]!;
    const anoRef = ultima.mes.month.slice(0, 4);
    const mesesAno = ordenadas.filter((o) => o.mes.month.startsWith(anoRef));
    const anoCents = mesesAno.reduce(
      (acc, o) => acc + o.mes.premium_cents + o.mes.adjustment_cents,
      0,
    );
    const mesCents = ultima.mes.premium_cents + ultima.mes.adjustment_cents;

    return {
      mesCents,
      anoCents,
      mesRef: ultima.mes.month,
      anoRef,
      atualizadoTexto: `Última atualização: ${formatarDataHora(ultima.publicado_em)} (corte ${formatarData(ultima.corte)})`,
      badgeText: 'Publicada',
      badgeClass: 'badge badge-success',
    };
  }

  return null;
}

export function ProducaoEscolhaPage() {
  useDocumentTitle('Produção');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();

  const [reloadBradesco, setReloadBradesco] = useState(0);
  const [reloadJustos, setReloadJustos] = useState(0);

  const [bradesco, setBradesco] = useState<BradescoCardState>({
    status: 'loading',
    referencias: null,
    visaoMes: null,
    visaoAno: null,
    errorMsg: null,
  });

  const [justos, setJustos] = useState<JustosCardState>({
    status: 'loading',
    data: null,
    errorMsg: null,
  });

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getReferenciasProducao(controller.signal)
      .then(async (refs) => {
        if (!active) return;
        const temSnapshot = Boolean(refs.atual !== null || refs.premio.length > 0);
        if (!temSnapshot) {
          setBradesco({
            status: 'empty',
            referencias: refs,
            visaoMes: null,
            visaoAno: null,
            errorMsg: null,
          });
          return;
        }

        const refParam = refs.atual?.referencia;
        const [visaoMes, visaoAno] = await Promise.all([
          getVisaoGeralProducao({ referencia: refParam, periodo: 'mes' }, controller.signal),
          getVisaoGeralProducao({ referencia: refParam, periodo: 'ano' }, controller.signal),
        ]);
        if (!active) return;

        setBradesco({
          status: 'ok',
          referencias: refs,
          visaoMes,
          visaoAno,
          errorMsg: null,
        });
      })
      .catch((error: unknown) => {
        if (!active || isAbortError(error)) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error instanceof ApiError && error.status === 403) {
          setBradesco({
            status: 'forbidden',
            referencias: null,
            visaoMes: null,
            visaoAno: null,
            errorMsg: null,
          });
          return;
        }
        setBradesco({
          status: 'error',
          referencias: null,
          visaoMes: null,
          visaoAno: null,
          errorMsg: 'Não foi possível carregar os dados do Bradesco.',
        });
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadBradesco, handleUnauthorized]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    lerConfiguracao(controller.signal)
      .then(async (cfg) => {
        if (!active) return;

        let consultaSelecionada: ConsultaJustos | null = null;

        if (cfg.editor) {
          const resTitulares = await apiFetch('/justos/renda/titulares', {
            signal: controller.signal,
          });
          const titulares = (await resTitulares.json()) as TitularJustos[];
          if (titulares.length > 0) {
            const consultas = await Promise.all(
              titulares.map(async (titular) => {
                const res = await apiFetch(
                  `/justos/renda?usuario_id=${encodeURIComponent(titular.id)}`,
                  { signal: controller.signal },
                );
                return (await res.json()) as ConsultaJustos;
              }),
            );
            consultaSelecionada = escolherConsultaJustos(consultas);
          }
        } else if (user) {
          const res = await apiFetch(
            `/justos/renda?usuario_id=${encodeURIComponent(user.id)}`,
            { signal: controller.signal },
          );
          consultaSelecionada = (await res.json()) as ConsultaJustos;
        }

        if (!active) return;

        const resumo = resumirJustos(consultaSelecionada);
        if (!resumo) {
          setJustos({ status: 'empty', data: null, errorMsg: null });
          return;
        }

        setJustos({ status: 'ok', data: resumo, errorMsg: null });
      })
      .catch((error: unknown) => {
        if (!active || isAbortError(error)) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error instanceof ApiError && error.status === 403) {
          setJustos({ status: 'forbidden', data: null, errorMsg: null });
          return;
        }
        setJustos({
          status: 'error',
          data: null,
          errorMsg: 'Não foi possível carregar os dados da Justos.',
        });
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadJustos, user, handleUnauthorized]);

  const retryBradesco = useCallback(() => {
    setBradesco((prev) => ({ ...prev, status: 'loading', errorMsg: null }));
    setReloadBradesco((k) => k + 1);
  }, []);

  const retryJustos = useCallback(() => {
    setJustos((prev) => ({ ...prev, status: 'loading', errorMsg: null }));
    setReloadJustos((k) => k + 1);
  }, []);

  const isComercial = bradesco.visaoMes?.escopo === 'carteira' || user?.papel === 'comercial';
  const bradescoRegra = isComercial
    ? 'Realizado da sua carteira no Power BI e no Mapa de Produção.'
    : 'Realizado do grupo no Power BI e no Mapa de Produção.';

  const bradescoAtualizadoAte =
    bradesco.visaoMes?.atualizado_ate ??
    bradesco.visaoAno?.atualizado_ate ??
    bradesco.referencias?.atual?.referencia ??
    null;

  const bradescoBadge = (() => {
    switch (bradesco.status) {
      case 'loading':
        return { cls: 'badge', text: 'Carregando…' };
      case 'forbidden':
        return { cls: 'badge badge-warn', text: 'Sem acesso' };
      case 'error':
        return { cls: 'badge badge-error', text: 'Erro ao carregar' };
      case 'empty':
        return { cls: 'badge', text: 'Sem dados' };
      case 'ok':
        if (!bradesco.visaoMes?.tem_pel) {
          return { cls: 'badge badge-warn', text: 'Sem Mapa/BI' };
        }
        return { cls: 'badge badge-success', text: 'Atualizado' };
    }
  })();

  const justosBadge = (() => {
    switch (justos.status) {
      case 'loading':
        return { cls: 'badge', text: 'Carregando…' };
      case 'forbidden':
        return { cls: 'badge badge-warn', text: 'Sem acesso' };
      case 'error':
        return { cls: 'badge badge-error', text: 'Erro ao carregar' };
      case 'empty':
        return { cls: 'badge', text: 'Sem dados' };
      case 'ok':
        return {
          cls: justos.data?.badgeClass ?? 'badge badge-success',
          text: justos.data?.badgeText ?? 'Atualizado',
        };
    }
  })();

  return (
    <AppShell sectionTitle="Produção">
      <div className="p1-intro">
        <div>
          <h1 className="page-title">Produção</h1>
          <p className="page-desc">
            Escolha a seguradora para consultar a produção e o menu próprio de cada fonte.
          </p>
        </div>
        <div className="p1-no-sum-note" role="note">
          <span className="p1-no-sum-dot" aria-hidden="true" />
          <span>
            Bradesco e Justos medem produção de formas diferentes e{' '}
            <strong>nunca são somados</strong>.
          </span>
        </div>
      </div>

      <div className="p1-doors-grid" role="region" aria-label="Escolha da seguradora">
        <article
          className="p1-door-card p1-door-bradesco"
          aria-labelledby="escolha-bradesco-titulo"
        >
          <h2 id="escolha-bradesco-titulo" className="sr-only">
            Bradesco
          </h2>
          <div className="p1-door-head">
            <span className="seg-logo-plate">
              <img src="/seguradoras/bradesco.svg" alt="Bradesco" />
            </span>
            <span className={bradescoBadge.cls}>
              <span className="badge-dot" aria-hidden="true" />
              <span>{bradescoBadge.text}</span>
            </span>
          </div>

          <div className="p1-rule-box">
            <strong>O que este número representa:</strong> {bradescoRegra}
          </div>

          {bradesco.status === 'loading' ? (
            <div className="p1-metrics-pair" aria-busy="true" aria-label="Carregando Bradesco">
              <div className="skeleton-block" style={{ height: '78px' }} />
              <div className="skeleton-block" style={{ height: '78px' }} />
            </div>
          ) : bradesco.status === 'forbidden' ? (
            <p className="field-hint">
              Seu perfil não tem acesso aos dados de produção do Bradesco.
            </p>
          ) : bradesco.status === 'error' ? (
            <div className="alert alert-error" role="alert">
              <span>{bradesco.errorMsg}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={retryBradesco}
              >
                Tentar novamente
              </button>
            </div>
          ) : (
            <div className="p1-metrics-pair">
              <div className="p1-metric-box">
                <span className="p1-metric-label">Produção do mês</span>
                <span className="p1-metric-val">
                  {bradesco.status === 'empty' || !bradesco.visaoMes?.kpis.realizado
                    ? '—'
                    : formatarMoeda(bradesco.visaoMes.kpis.realizado.valor)}
                </span>
                <span className="p1-metric-sub">
                  {bradesco.status === 'empty'
                    ? 'Sem relatório importado'
                    : !bradesco.visaoMes?.tem_pel
                      ? 'Sem Mapa/BI importado'
                      : bradesco.visaoMes.kpis.pct_real_obj != null
                        ? `${formatarPctPontos(bradesco.visaoMes.kpis.pct_real_obj.valor)} do objetivo`
                        : `${formatarInteiro(bradesco.visaoMes.kpis.corretoras_ativas)} corretoras ativas`}
                </span>
              </div>
              <div className="p1-metric-box">
                <span className="p1-metric-label">Produção do ano</span>
                <span className="p1-metric-val">
                  {bradesco.status === 'empty' || !bradesco.visaoAno?.kpis.realizado
                    ? '—'
                    : formatarMoeda(bradesco.visaoAno.kpis.realizado.valor)}
                </span>
                <span className="p1-metric-sub">
                  {bradesco.status === 'empty'
                    ? 'Aguardando importação'
                    : !bradesco.visaoAno?.tem_pel
                      ? 'Aguardando Mapa/BI'
                      : `${formatarInteiro(bradesco.visaoAno.kpis.corretoras_ativas)} de ${formatarInteiro(bradesco.visaoAno.kpis.corretoras_total)} corretoras ativas`}
                </span>
              </div>
            </div>
          )}

          <div className="p1-door-foot">
            <span className="p1-updated-text">
              {bradesco.status === 'loading'
                ? 'Consultando última atualização…'
                : bradesco.status === 'forbidden'
                  ? 'Acesso restrito'
                  : bradesco.status === 'error'
                    ? 'Falha na consulta'
                    : bradescoAtualizadoAte
                      ? `Última atualização: ${formatarData(bradescoAtualizadoAte)}`
                      : 'Sem atualização registrada'}
            </span>
            {bradesco.status !== 'forbidden' ? (
              <Link to="/producao/bradesco" className="p1-open-cta">
                Abrir Bradesco →
              </Link>
            ) : null}
          </div>
        </article>

        <article className="p1-door-card p1-door-justos" aria-labelledby="escolha-justos-titulo">
          <h2 id="escolha-justos-titulo" className="sr-only">
            Justos
          </h2>
          <div className="p1-door-head">
            <span className="seg-logo-plate">
              <img src="/seguradoras/justos.svg" alt="Justos" />
            </span>
            <span className={justosBadge.cls}>
              <span className="badge-dot" aria-hidden="true" />
              <span>{justosBadge.text}</span>
            </span>
          </div>

          <div className="p1-rule-box">
            <strong>O que este número representa:</strong> Prêmio cheio na emissão das apólices,
            contado uma única vez.
          </div>

          {justos.status === 'loading' ? (
            <div className="p1-metrics-pair" aria-busy="true" aria-label="Carregando Justos">
              <div className="skeleton-block" style={{ height: '78px' }} />
              <div className="skeleton-block" style={{ height: '78px' }} />
            </div>
          ) : justos.status === 'forbidden' ? (
            <p className="field-hint">
              Seu perfil não tem acesso aos dados de produção da Justos.
            </p>
          ) : justos.status === 'error' ? (
            <div className="alert alert-error" role="alert">
              <span>{justos.errorMsg}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={retryJustos}
              >
                Tentar novamente
              </button>
            </div>
          ) : (
            <div className="p1-metrics-pair">
              <div className="p1-metric-box">
                <span className="p1-metric-label">Produção do mês</span>
                <span className="p1-metric-val">
                  {justos.status === 'empty' || justos.data?.mesCents === null || justos.data === null
                    ? '—'
                    : reais(justos.data.mesCents)}
                </span>
                <span className="p1-metric-sub">
                  {justos.status === 'empty' || !justos.data?.mesRef
                    ? 'Nenhuma emissão publicada'
                    : formatarCompetencia(justos.data.mesRef)}
                </span>
              </div>
              <div className="p1-metric-box">
                <span className="p1-metric-label">Produção do ano</span>
                <span className="p1-metric-val">
                  {justos.status === 'empty' || justos.data?.anoCents === null || justos.data === null
                    ? '—'
                    : reais(justos.data.anoCents)}
                </span>
                <span className="p1-metric-sub">
                  {justos.status === 'empty' || !justos.data?.anoRef
                    ? 'Sem histórico'
                    : `Acumulado ${justos.data.anoRef}`}
                </span>
              </div>
            </div>
          )}

          <div className="p1-door-foot">
            <span className="p1-updated-text">
              {justos.status === 'loading'
                ? 'Consultando última atualização…'
                : justos.status === 'forbidden'
                  ? 'Acesso restrito'
                  : justos.status === 'error'
                    ? 'Falha na consulta'
                    : justos.status === 'empty' || !justos.data
                      ? 'Nenhuma coleta realizada'
                      : justos.data.atualizadoTexto}
            </span>
            {justos.status !== 'forbidden' ? (
              <Link to="/producao/justos" className="p1-open-cta">
                Abrir Justos →
              </Link>
            ) : null}
          </div>
        </article>
      </div>

      {/* O comercial só tem fechamento e conferência quando é o titular da Justos. */}
      <div className="row-actions" style={{ marginTop: '16px' }}>
        {podeVerYouse(user?.papel) ? (
          <Link to="/producao/youse" className="btn btn-secondary btn-sm">
            Abrir Youse →
          </Link>
        ) : null}
        {podeVerSuhai(user?.papel) ? (
          <Link to="/producao/suhai" className="btn btn-secondary btn-sm">
            Abrir Suhai →
          </Link>
        ) : null}
        {podeVerMapfre(user?.papel) ? (
          <Link to="/producao/mapfre" className="btn btn-secondary btn-sm">
            Abrir MAPFRE →
          </Link>
        ) : null}
        {podeVerEzze(user?.papel) ? (
          <Link to="/producao/ezze" className="btn btn-secondary btn-sm">
            Abrir Ezze →
          </Link>
        ) : null}
        {user && (user.papel !== 'comercial' || justos.status === 'ok') ? (
          <>
            <Link to="/producao/conferencia" className="btn btn-secondary btn-sm">
              Abrir conferência de valores →
            </Link>
            <Link to="/producao/fechamento" className="btn btn-secondary btn-sm">
              Abrir fechamento mensal →
            </Link>
          </>
        ) : null}
      </div>
    </AppShell>
  );
}
