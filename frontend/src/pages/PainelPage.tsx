import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { MotionConfig } from 'motion/react';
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
import { BarraValor } from '../components/comum/BarraValor';
import { Decisoes, type ItemDecisao } from '../components/comum/Decisoes';
import { Numero } from '../components/comum/Numero';
import '../components/painel/painel.css';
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

const CELULAR = '(max-width: 640px)';

function useCelular(): boolean {
  const [celular, setCelular] = useState(
    () => (typeof window.matchMedia === 'function' ? window.matchMedia(CELULAR).matches : false),
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia(CELULAR);
    const mudou = () => setCelular(mq.matches);
    mudou();
    mq.addEventListener('change', mudou);
    return () => mq.removeEventListener('change', mudou);
  }, []);
  return celular;
}

function formatarDiaCurto(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate);
  if (match) {
    return `${match[3]}/${match[2]}`;
  }
  return isoDate;
}

function plural(n: number, um: string, varios: string): string {
  return `${formatarInteiro(n)} ${n === 1 ? um : varios}`;
}

function listarNomes(nomes: string[]): string {
  const resto = nomes.length - 3;
  const lista = resto > 0 ? [...nomes.slice(0, 3), `mais ${resto}`] : nomes;
  return new Intl.ListFormat('pt-BR').format(lista);
}

export function PainelPage() {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const { theme } = useTheme();
  const isGestor = user?.papel === 'gestor';

  const [dias, setDias] = useState<DiasPainel>(30);
  const [reloadKey, setReloadKey] = useState(0);
  const [forbidden, setForbidden] = useState(false);
  const celular = useCelular();
  const [mostrarTodas, setMostrarTodas] = useState(false);

  const [resumo, setResumo] = useState<PainelResumo | null>(null);
  const [acessosPorDia, setAcessosPorDia] = useState<PainelAcessosDia[]>([]);
  const [ultimoAcesso, setUltimoAcesso] = useState<PainelUltimoAcessoItem[]>([]);

  const [settledPeriodoKey, setSettledPeriodoKey] = useState<string | null>(null);
  const [settledUltimoKey, setSettledUltimoKey] = useState<string | null>(null);
  const [erroPeriodo, setErroPeriodo] = useState<string | null>(null);
  const [erroLista, setErroLista] = useState<string | null>(null);

  // Período dos números na tela: só muda quando a resposta chega.
  const [resumoDias, setResumoDias] = useState<DiasPainel>(30);
  // Hora em que o último acesso foi lido; null enquanto não há leitura boa.
  const [lidoEm, setLidoEm] = useState<number | null>(null);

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
        setResumoDias(dias);
        setAcessosPorDia(acessosData);
        setForbidden(false);
        setErroPeriodo(null);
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
        setErroPeriodo('Não foi possível carregar os indicadores do painel.');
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
        setLidoEm(Date.now());
        setErroLista(null);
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
        setLidoEm(null);
        setErroLista('Não foi possível carregar o último acesso dos usuários.');
      })
      .finally(() => {
        if (!active) return;
        setSettledUltimoKey(periodoKey);
      });

    return () => {
      active = false;
      controller.abort();
    };
    // Relida também na troca de período: o número "Entraram" sai desta lista.
  }, [isGestor, periodoKey, handleUnauthorized]);

  const loadingPeriodo = settledPeriodoKey !== periodoKey;
  const loadingUltimo = settledUltimoKey !== periodoKey;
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

  const listaLida = lidoEm !== null && !loadingUltimo;
  const limite = (lidoEm ?? 0) - resumoDias * 86_400_000;
  const semEntrar = listaLida
    ? ultimoAcesso.filter(
        (item) => !item.ultimo_acesso_em || Date.parse(item.ultimo_acesso_em) <= limite,
      )
    : [];
  const nunca = semEntrar.filter((item) => !item.ultimo_acesso_em).length;
  const cadastradas = listaLida ? ultimoAcesso.length : 0;
  // Número e barra saem da mesma leitura; sem a lista, vale o resumo.
  const entraram =
    cadastradas > 0 ? cadastradas - semEntrar.length : (resumo?.usuarios_ativos ?? 0);
  const situacoes = [
    { id: 'ok', rotulo: 'Entraram', selo: 'No período', n: entraram },
    { id: 'espera', rotulo: 'Não entraram no período', selo: 'Sem acesso', n: semEntrar.length - nunca },
    { id: 'ruim', rotulo: 'Nunca entraram', selo: 'Nunca acessou', n: nunca },
  ] as const;

  const verLista = () => {
    setMostrarTodas(true);
    const titulo = document.getElementById('ultimo-acesso-heading');
    titulo?.focus({ preventScroll: true });
    titulo?.closest('section')?.scrollIntoView?.({ block: 'start' });
  };

  const pendencias: ItemDecisao[] = [];
  if (resumo && resumo.eventos_seguranca > 0) {
    pendencias.push({
      id: 'seguranca',
      titulo: plural(resumo.eventos_seguranca, 'evento de segurança', 'eventos de segurança'),
      texto: `Nos últimos ${resumoDias} dias: senha errada, falha de 2FA, troca de papel ou acesso revogado, por exemplo.`,
      acoes: (
        <Link to="/auditoria" className="btn btn-primary">
          Abrir a Auditoria
        </Link>
      ),
    });
  }
  if (resumo && resumo.convites_pendentes > 0) {
    pendencias.push({
      id: 'convites',
      titulo: plural(resumo.convites_pendentes, 'convite esperando aceite', 'convites esperando aceite'),
      texto: 'Quem foi convidado ainda não criou o acesso.',
      acoes: (
        <Link to="/usuarios" className="btn btn-secondary">
          Abrir Usuários
        </Link>
      ),
    });
  }
  if (semEntrar.length > 0) {
    pendencias.push({
      id: 'sem-entrar',
      titulo: `${plural(semEntrar.length, 'pessoa', 'pessoas')} sem entrar nos últimos ${resumoDias} dias`,
      texto: `${listarNomes(semEntrar.map((item) => item.nome))}.`,
      acoes: (
        <button type="button" className="btn btn-secondary" onClick={verLista}>
          Ver na lista
        </button>
      ),
    });
  }

  const recolhida = celular && !mostrarTodas && ultimoAcesso.length > 5;
  const pessoasVisiveis = recolhida ? ultimoAcesso.slice(0, 5) : ultimoAcesso;

  return (
    <AppShell sectionTitle="Painel" wide>
      <MotionConfig reducedMotion="user">
      <div className="page-header">
        <div>
          <h1 className="page-title">Painel</h1>
          <p className="page-desc">
            Quem está usando o CRM, o que pede atenção e os acessos dos últimos {dias} dias.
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

      {erroPeriodo || erroLista ? (
        <ProducaoErro
          mensagem={[erroPeriodo, erroLista].filter(Boolean).join(' ')}
          onRetry={() => {
            setErroPeriodo(null);
            setErroLista(null);
            setReloadKey((prev) => prev + 1);
          }}
        />
      ) : null}

      {loadingInicial ? (
        <ProducaoSkeleton label="Carregando painel…" />
      ) : resumo ? (
        <>
          <div className="painel-topo">
            <section className="painel-quem" aria-label="Indicadores do painel">
              <h2>Quem entrou no CRM</h2>
              <Numero texto={formatarInteiro(entraram)} />
              <p className="painel-frase">
                {cadastradas > 0
                  ? `de ${plural(cadastradas, 'pessoa cadastrada', 'pessoas cadastradas')} `
                  : entraram === 1
                    ? 'pessoa '
                    : 'pessoas '}
                {entraram === 1 ? 'entrou' : 'entraram'} nos últimos {resumoDias} dias
              </p>
              {cadastradas > 0 ? (
                <BarraValor
                  titulo="Pessoas cadastradas por situação"
                  coluna="Situação"
                  estados={situacoes.map(({ id, rotulo, n }) => ({ id, rotulo: `${rotulo}: ${n}` }))}
                  itens={situacoes.map(({ id, rotulo, selo, n }) => ({
                    id,
                    nome: rotulo,
                    selo,
                    estado: id,
                    valor: n,
                    texto: plural(n, 'pessoa', 'pessoas'),
                  }))}
                  centro={{
                    valor: plural(cadastradas, 'pessoa', 'pessoas'),
                    rotulo: cadastradas === 1 ? 'cadastrada' : 'cadastradas',
                  }}
                />
              ) : null}
              <dl className="painel-fatos">
                <div>
                  <dt>Entradas no período</dt>
                  <dd>{formatarInteiro(resumo.acessos)}</dd>
                </div>
                <div>
                  <dt>Convites criados no período</dt>
                  <dd>{formatarInteiro(resumo.convites_criados)}</dd>
                </div>
              </dl>
            </section>

            <Decisoes
              rotulo="Precisa de você"
              titulo={
                pendencias.length > 0
                  ? plural(pendencias.length, 'ponto para olhar', 'pontos para olhar')
                  : 'Nada para olhar'
              }
              vazio={
                cadastradas > 0
                  ? 'Sem evento de segurança, sem convite esperando e todos entraram no período.'
                  : 'Sem evento de segurança no período e sem convite esperando.'
              }
              itens={pendencias}
            />
          </div>

          <section className="chart-card painel-acessos">
            <div className="chart-card-head">
              <div>
                <h2 className="chart-card-title">Acessos por dia</h2>
                <p className="chart-card-sub">
                  Quantas vezes alguém entrou em cada dia, nos últimos {resumoDias} dias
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
                descricao={`Ninguém entrou nos últimos ${resumoDias} dias.`}
              />
            ) : (
              <EChart
                option={acessosOption}
                ariaLabel={`Gráfico de acessos por dia nos últimos ${resumoDias} dias`}
                height={260}
              />
            )}
          </section>

          <section className="table-wrap painel-lista" aria-labelledby="ultimo-acesso-heading">
            <div className="chart-card-head">
              <div>
                <h2 id="ultimo-acesso-heading" className="chart-card-title" tabIndex={-1}>
                  Último acesso
                </h2>
                <p className="chart-card-sub">
                  Data e hora do acesso mais recente de cada usuário cadastrado
                  {erroLista && ultimoAcesso.length > 0 ? ' (leitura anterior)' : null}
                </p>
              </div>
            </div>

            {loadingUltimo && ultimoAcesso.length === 0 ? (
              <div className="empty-state" role="status" aria-live="polite">
                <p className="empty-desc">Carregando último acesso…</p>
              </div>
            ) : lidoEm === null && ultimoAcesso.length === 0 ? (
              <div className="empty-state">
                <p className="empty-desc">Não foi possível ler o último acesso.</p>
              </div>
            ) : ultimoAcesso.length === 0 ? (
              <div className="empty-state">
                <p className="empty-desc">Nenhum usuário encontrado.</p>
              </div>
            ) : (
              <div className="table-scroll">
                <table className="data-table" role="table">
                  <caption className="sr-only">Último acesso de cada usuário</caption>
                  <thead role="rowgroup">
                    <tr role="row">
                      <th scope="col" role="columnheader">Nome</th>
                      <th scope="col" role="columnheader">E-mail</th>
                      <th scope="col" role="columnheader">Papel</th>
                      <th scope="col" role="columnheader">Último acesso</th>
                    </tr>
                  </thead>
                  <tbody role="rowgroup">
                    {pessoasVisiveis.map((item) => (
                      <tr key={item.usuario_id} role="row">
                        <td role="cell">{item.nome}</td>
                        <td className="mono" role="cell">{item.email}</td>
                        <td role="cell">
                          <span className="badge badge-neutral">
                            {PAPEL_LABEL[item.papel] ?? item.papel}
                          </span>
                        </td>
                        <td
                          className="tabular"
                          role="cell"
                          data-rotulo={item.ultimo_acesso_em ? 'Último acesso:' : undefined}
                        >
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
            {recolhida ? (
              <div className="painel-ver-todas">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={verLista}
                >
                  Ver todas
                </button>
              </div>
            ) : null}
          </section>
        </>
      ) : null}
      </MotionConfig>
    </AppShell>
  );
}
