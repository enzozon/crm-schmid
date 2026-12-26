import { lazy, memo, Suspense, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  downloadRegioesXlsx,
  getReferenciasProducao,
  getRegioesProducao,
  type RegioesParams,
  type RegioesProducao,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconDownload } from '../../components/Icons';
import { EChart } from '../../components/producao/EChart';
import {
  ProducaoErro,
  ProducaoSkeleton,
  ProducaoVazio,
} from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import {
  listarReferenciasPel,
  SeletorReferencia,
} from '../../components/producao/SeletorReferencia';
import {
  buildAxisStyle,
  buildTooltipStyle,
  getChartPalette,
} from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  FONTE_CURTA,
  PERIODO_LABEL,
  PRODUTOS_LISTA,
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda2 as moeda,
  formatarPctPontos as pct,
  podeImportarProducao,
} from '../../utils/producaoFormat';

import { MapaCorretoras } from '../../components/producao/mapa/MapaCorretoras';
import { RankingCorretoras } from '../../components/producao/mapa/RankingCorretoras';
import type { Divisao, Interacao } from '../../components/producao/mapa/modelo';
import '../../components/producao/mapa/mapa.css';

function SemMapa() {
  return (
    <p className="col-12" role="status">
      Mapa indisponível. Consulte a tabela de regiões.
    </p>
  );
}

const Mapa = lazy(() =>
  import('../../components/producao/mapa/Mapa').catch(() => ({
    default: SemMapa,
  })),
);

type Regiao = RegioesProducao['regioes'][number];
type Corretor = RegioesProducao['corretores'][number];

function crescimento(valor: number | null) {
  return pct(valor, 1, true);
}

function cobertura({ com_base, total }: Regiao['cobertura_cresc']) {
  return `${com_base} de ${total} ${total === 1 ? 'corretor' : 'corretores'}`;
}

function Indicadores({ kpis }: { kpis: RegioesProducao['kpis'] }) {
  const [progresso, setProgresso] = useState(() =>
    window.matchMedia?.('(prefers-reduced-motion: no-preference)').matches ? 0 : 1,
  );
  useEffect(() => {
    if (!window.matchMedia?.('(prefers-reduced-motion: no-preference)').matches) return;
    const inicio = performance.now();
    let frame = requestAnimationFrame(passo);
    function passo(agora: number) {
      const t = Math.min(1, Math.max(0, (agora - inicio) / 280));
      setProgresso(1 - (1 - t) ** 3);
      if (t < 1) frame = requestAnimationFrame(passo);
    }
    return () => cancelAnimationFrame(frame);
  }, []);

  const { total, corretores_ativos, regiao_lider, variacao_mes_anterior, cresc_total } = kpis;
  const itens = [
    ['Realizado total', total?.valor ?? null, moeda, total?.fonte ? FONTE_CURTA[total.fonte] : ''],
    ['Variação mensal', variacao_mes_anterior, crescimento, 'Versus mês anterior'],
    ['Corretores ativos', corretores_ativos, formatarInteiro, 'Realizado positivo'],
    [
      'Crescimento',
      cresc_total,
      crescimento,
      kpis.cobertura_cresc
        ? `Versus ano anterior · ${cobertura(kpis.cobertura_cresc)}`
        : 'Versus ano anterior',
    ],
  ] as const;
  return (
    <section
      className="kpi-grid"
      aria-label="Indicadores principais"
      style={{ overflowWrap: 'anywhere' }}
    >
      {itens.map(([titulo, valor, formatar, detalhe], i) => (
        <article key={titulo} className={i === 0 ? 'kpi-card kpi-hero' : 'kpi-card'}>
          <div className="kpi-label">{titulo}</div>
          <div
            className="kpi-value"
            style={i === 0 ? { fontSize: 'clamp(17px, 1.7vw, 26px)' } : undefined}
          >
            {progresso < 1 && valor !== null ? (
              <>
                <span aria-hidden="true">{formatar(valor * progresso)}</span>
                <span className="sr-only">{formatar(valor)}</span>
              </>
            ) : (
              formatar(valor)
            )}
          </div>
          <div className="kpi-sub">{detalhe}</div>
        </article>
      ))}
      <article className="kpi-card">
        <div className="kpi-label">Região líder</div>
        <div className="kpi-value" style={{ fontSize: 19 }}>
          {regiao_lider ?? '—'}
        </div>
        <div className="kpi-sub">Maior realizado</div>
      </article>
    </section>
  );
}

const Grafico = memo(function Grafico({ dados }: { dados: RegioesProducao }) {
  const { regioes, responsaveis } = dados;
  const [paleta, setPaleta] = useState(getChartPalette);
  useEffect(() => {
    const observer = new MutationObserver(() => setPaleta(getChartPalette()));
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
    return () => observer.disconnect();
  }, []);
  const eixo = buildAxisStyle(paleta);
  return (
    <section className="chart-card col-8">
      <h2 className="chart-card-title">Realizado por região</h2>
      <div className="chart-legend">
        {responsaveis.map((r) => (
          <span className="chart-legend-item" key={r.id}>
            <span className="chart-legend-swatch" style={{ backgroundColor: r.cor }} />
            {r.nome}
          </span>
        ))}
      </div>
      <EChart
        ariaLabel="Realizado em reais por região e responsável. Detalhes na tabela de regiões."
        height={Math.max(190, regioes.length * 32 + 36)}
        option={{
          animation: false,
          grid: { containLabel: true, left: 0, right: 25, top: 4, bottom: 4 },
          tooltip: { ...buildTooltipStyle(paleta), valueFormatter: moeda },
          xAxis: {
            ...eixo,
            type: 'value',
            axisLabel: {
              ...eixo.axisLabel,
              formatter: formatarEixoCurto,
              hideOverlap: true,
            },
          },
          yAxis: {
            ...eixo,
            type: 'category',
            inverse: true,
            data: regioes.map((r) => r.nome),
            axisLabel: {
              ...eixo.axisLabel,
              color: paleta.fg2,
              width: 108,
              overflow: 'break',
              interval: 0,
            },
            splitLine: { show: false },
          },
          series: responsaveis.map((r) => ({
            type: 'bar',
            stack: 'realizado',
            name: r.nome,
            barMaxWidth: 18,
            itemStyle: {
              color: r.cor,
              borderColor: paleta.surface,
              borderWidth: 1,
            },
            data: regioes.map(
              (regiao) =>
                regiao.por_responsavel.find((p) => p.responsavel_id === r.id)?.realizado ?? 0,
            ),
          })),
        }}
      />
    </section>
  );
});

function NomeCorretor({ corretor }: { corretor: Corretor }) {
  return (
    <div>
      {corretor.id ? (
        <Link
          className="corretor-link"
          to={`/producao/bradesco/corretoras/${encodeURIComponent(corretor.id)}`}
        >
          {corretor.nome}
        </Link>
      ) : (
        corretor.nome
      )}
      <div className="kpi-sub">
        {[corretor.municipio, corretor.responsavel_nome].filter(Boolean).join(' · ')}
      </div>
    </div>
  );
}

function LinhaRegiao({ regiao, interacao }: { regiao: Regiao; interacao: Interacao }) {
  const { aberta: codigo, selecionar, destacar, destaque } = interacao;
  const aberta = codigo === regiao.codigo;
  return (
    <>
      <tr
        className={destaque === regiao.codigo ? 'mapa-linha-ativa' : undefined}
        onMouseEnter={() => destacar(regiao.codigo)}
        onMouseLeave={() => destacar(null)}
        onFocus={() => destacar(regiao.codigo)}
        onBlur={() => destacar(null)}
      >
        <th scope="row">
          {regiao.top.length ? (
            <button
              className="btn btn-ghost btn-sm"
              type="button"
              aria-expanded={aberta}
              onClick={() => selecionar(aberta ? null : regiao.codigo)}
            >
              <span aria-hidden="true">{aberta ? '−' : '+'}</span> {regiao.nome}
            </button>
          ) : (
            regiao.nome
          )}
        </th>
        <td className="num-col" data-rotulo="Corretores">
          {formatarInteiro(regiao.n_corretores)}
        </td>
        <td className="num-col" data-rotulo="Realizado">
          <strong>{moeda(regiao.realizado)}</strong>
        </td>
        <td className="num-col" data-rotulo="Objetivo">
          {moeda(regiao.objetivo)}
        </td>
        <td className="num-col" data-rotulo="Realizado / objetivo">
          {pct(regiao.pct_real_obj)}
          {regiao.pct_real_obj === null ? (
            <div className="kpi-sub">Sem objetivo comparável</div>
          ) : (
            regiao.objetivo_cobertura < 1 && (
              <div className="kpi-sub">
                Parcial · cobertura de {pct(regiao.objetivo_cobertura * 100)}
              </div>
            )
          )}
        </td>
        <td className="num-col" data-rotulo="Crescimento anual">
          {crescimento(regiao.cresc)}
          {regiao.cobertura_cresc.total > 0 && (
            <div className="kpi-sub">({cobertura(regiao.cobertura_cresc)})</div>
          )}
        </td>
      </tr>
      {aberta && (
        <tr>
          <td colSpan={6}>
            <div className="chart-legend">
              {regiao.por_responsavel.map((r) => (
                <span key={r.responsavel_id} className="chart-legend-item">
                  <span className="chart-legend-swatch" style={{ backgroundColor: r.cor }} />
                  {r.nome} · {moeda(r.realizado)}
                </span>
              ))}
            </div>
          </td>
        </tr>
      )}
      {aberta &&
        regiao.top.map((c, i) => (
          <tr
            key={c.id ?? i}
            className={c.id && interacao.ponto === c.id ? 'mapa-linha-ativa' : undefined}
            onMouseEnter={() => destacar(regiao.codigo, c.id)}
            onMouseLeave={() => destacar(null)}
            onFocus={() => destacar(regiao.codigo, c.id)}
            onBlur={() => destacar(null)}
          >
            <td className="regioes-corretor" colSpan={2}>
              <NomeCorretor corretor={c} />
            </td>
            <td className="num-col" data-rotulo="Realizado">
              {moeda(c.realizado)}
            </td>
            <td className="num-col" data-rotulo="Objetivo">
              {moeda(c.objetivo)}
            </td>
            <td className="num-col" data-rotulo="Realizado / objetivo">
              {pct(c.pct_real_obj)}
            </td>
            <td className="num-col" data-rotulo="Crescimento anual">
              {crescimento(c.cresc)}
            </td>
          </tr>
        ))}
    </>
  );
}

function Ranking({ regioes, interacao }: { regioes: Regiao[]; interacao: Interacao }) {
  return (
    <section className="col-12">
      <h2 className="chart-card-title">Ranking de regiões</h2>
      <p className="chart-card-sub" style={{ marginBottom: 10 }}>
        Expanda uma região para ver o realizado por responsável e os cinco principais corretores.
      </p>
      <div className="table-wrap">
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabela de regiões">
          <table className="data-table regioes-ranking">
            <caption className="sr-only">Produção por região e principais corretores</caption>
            <thead>
              <tr>
                <th scope="col">Região</th>
                <th scope="col" className="num-col">
                  Corretores
                </th>
                <th scope="col" className="num-col">
                  Realizado
                </th>
                <th scope="col" className="num-col">
                  Objetivo
                </th>
                <th scope="col" className="num-col">
                  Realizado / objetivo
                </th>
                <th scope="col" className="num-col">
                  Crescimento anual
                </th>
              </tr>
            </thead>
            <tbody>
              {regioes.map((r) => (
                <LinhaRegiao key={r.codigo} regiao={r} interacao={interacao} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function Alertas({ corretores }: { corretores: Corretor[] }) {
  const linhas = corretores.filter((c) => c.alerta);
  return (
    <section className="chart-card col-4">
      <h2 className="chart-card-title">Alertas</h2>
      <p className="chart-card-sub" role="status">
        {linhas.length ? 'Em queda ou sem produção no período' : 'Nenhum alerta no período'}
      </p>
      <ul
        style={{
          margin: 0,
          padding: 0,
          listStyle: 'none',
          maxHeight: 280,
          overflowY: 'auto',
          fontSize: 14,
        }}
      >
        {linhas.map((c, i) => (
          <li
            key={c.id ?? i}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 10,
              padding: '10px 0',
              borderTop: '1px solid var(--border-hairline)',
              overflowWrap: 'anywhere',
            }}
          >
            <NomeCorretor corretor={c} />
            <div style={{ textAlign: 'right', flexShrink: 0 }}>
              {c.alerta === 'sem_producao' ? (
                <span className="badge badge-neutral">Sem produção</span>
              ) : (
                <span className="badge badge-warn">Em queda {crescimento(c.cresc)}</span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Faixas({ faixas, gestao }: { faixas: RegioesProducao['faixas']; gestao: boolean }) {
  const { fora_es, sem_localizacao: sem, diferenca_nao_discriminada: diferenca } = faixas;
  return (
    <section
      className="col-12"
      aria-label="Valores fora das regiões"
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 240px), 1fr))',
        gap: 12,
      }}
    >
      <article className="kpi-card">
        <h2 className="chart-card-title">Fora do ES</h2>
        <strong>{moeda(fora_es.realizado)}</strong>
        <div className="kpi-sub">Corretores · {fora_es.n_corretores}</div>
      </article>
      <article className="kpi-card">
        <h2 className="chart-card-title">Sem localização</h2>
        <strong>{moeda(sem.sem_municipio + (gestao ? sem.nao_vinculado : 0))}</strong>
        <div className="kpi-sub">Corretores · {sem.n_corretores}</div>
        {gestao && (
          <>
            <div className="kpi-sub">Sem município · {moeda(sem.sem_municipio)}</div>
            <Link className="corretor-link" to="/producao/bradesco/nao-vinculados">
              Não vinculados · {moeda(sem.nao_vinculado)}
            </Link>
          </>
        )}
        {sem.cidades_nao_reconhecidas.length > 0 && (
          <div className="kpi-sub">
            Cidades não reconhecidas · {sem.cidades_nao_reconhecidas.join(', ')}
          </div>
        )}
      </article>
      {gestao && diferenca !== null && (
        <article className="kpi-card">
          <h2 className="chart-card-title">Diferença não discriminada</h2>
          <strong>{moeda(diferenca)}</strong>
          <div className="kpi-sub">Total oficial menos a soma das linhas</div>
        </article>
      )}
    </section>
  );
}

export function ProducaoRegioesPage() {
  useDocumentTitle('Produção · Bradesco · Regiões');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const gestao = podeImportarProducao(user?.papel);
  const [referencias, setRefs] = useState<string[] | null>(null);
  const refs = referencias ?? [];
  const [opcoes, setOpcoes] = useState<RegioesProducao['responsaveis']>([]);
  const [filtros, setFiltros] = useState<RegioesParams>({
    periodo: 'mes',
    divisao: 'intermediaria',
  });
  const [dados, setDados] = useState<RegioesProducao | null>(null);
  const [erro, setErro] = useState(false);
  const [exportacao, setExportacao] = useState<'pronta' | 'baixando' | 'erro'>('pronta');

  const cache = useRef(new Map<string, RegioesProducao>());
  const [atualizando, setAtualizando] = useState(false);
  const [fixa, setFixa] = useState(false);
  const [busca, setBusca] = useState('');
  const [selecionada, selecionarCorretora] = useState<{ id: string } | null>(null);
  const [aberta, selecionar] = useState<string | null>(null);
  const [destaque, setDestaque] = useState<string | null>(null);
  const [ponto, setPonto] = useState<string | null>(null);
  const interacao: Interacao = {
    aberta,
    selecionar,
    destaque,
    ponto,
    destacar(codigo, id = null) {
      setDestaque(codigo);
      setPonto(id);
    },
  };

  function selecionarNoMapa(id: string | null) {
    selecionarCorretora(id === null ? null : { id });
    const regiao = dados?.ranking.find((c) => c.id === id)?.regiao;
    const codigo = dados?.regioes.find((r) => r.nome === regiao)?.codigo ?? null;
    selecionar(codigo);
    interacao.destacar(codigo, codigo && id);
  }

  function dividir(divisao: Divisao) {
    if (divisao !== filtros.divisao) filtrar({ divisao });
  }

  function filtrar(mudancas: RegioesParams) {
    if (exportacao === 'erro') setExportacao('pronta');
    setErro(false);
    setAtualizando(true);
    selecionar(null);
    interacao.destacar(null);
    setFiltros({ ...filtros, ...mudancas });
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function carregar() {
      if (!referencias) {
        const datas = listarReferenciasPel(await getReferenciasProducao(signal));
        if (!signal.aborted) setRefs(datas);
        return;
      }
      const chave = JSON.stringify([
        filtros.periodo,
        filtros.referencia,
        filtros.produto,
        filtros.responsavel_id,
        filtros.divisao,
      ]);
      const resposta = cache.current.get(chave) ?? (await getRegioesProducao(filtros, signal));
      if (signal.aborted) return;
      cache.current.set(chave, resposta);
      setDados(resposta);
      setAtualizando(false);
      if (!filtros.responsavel_id) setOpcoes(resposta.responsaveis);
    }
    carregar().catch((e: unknown) => {
      if (signal.aborted) return;
      if (e instanceof ApiError && e.status === 401) {
        clearSession();
        navigate('/entrar', { replace: true });
      } else setErro(true);
    });
    return () => controller.abort();
  }, [filtros, clearSession, navigate, referencias]);

  const vazio = !dados?.referencia || (!dados.corretores.length && !dados.kpis.total?.valor);

  async function baixar() {
    if (vazio) return;
    setExportacao('baixando');
    try {
      await downloadRegioesXlsx({ ...filtros, referencia: dados?.referencia });
      setExportacao('pronta');
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        clearSession();
        navigate('/entrar', { replace: true });
      }
      setExportacao('erro');
    }
  }

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav atualizadoAte={refs[0]} />
      <div className="page-header">
        <div>
          <h1 className="page-title">Regiões do Espírito Santo</h1>
          <p className="page-desc">
            Produção Bradesco · {gestao ? 'Grupo e carteiras' : 'Minha carteira'}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary regioes-exportar"
          onClick={baixar}
          disabled={atualizando || vazio || exportacao === 'baixando'}
        >
          {IconDownload} {exportacao === 'baixando' ? 'Baixando…' : 'Baixar planilha'}
        </button>
      </div>
      {exportacao === 'erro' && (
        <ProducaoErro mensagem="Não foi possível baixar a planilha." onRetry={baixar} />
      )}
      <div
        className="prod-filters"
        style={{ position: 'static' }}
        role="region"
        aria-label="Filtros da produção"
      >
        <div className="prod-filters-row">
          <SeletorReferencia
            id="regioes-ref"
            referencias={refs}
            valor={filtros.referencia ?? dados?.referencia ?? refs[0] ?? ''}
            onChange={(referencia) => filtrar({ referencia })}
          />
          <div className="seg-control" role="group" aria-label="Período">
            {(['mes', 'ano'] as const).map((periodo) => (
              <button
                type="button"
                key={periodo}
                className="seg-btn"
                aria-pressed={periodo === filtros.periodo}
                onClick={() => {
                  if (periodo !== filtros.periodo) filtrar({ periodo });
                }}
              >
                {PERIODO_LABEL[periodo]}
              </button>
            ))}
          </div>
          <select
            className="select prod-select"
            aria-label="Produto"
            value={filtros.produto ?? ''}
            onChange={(e) =>
              filtrar({
                produto: PRODUTOS_LISTA.find((p) => p.codigo === e.target.value)?.codigo,
              })
            }
          >
            <option value="">Todos os produtos</option>
            {PRODUTOS_LISTA.map((p) => (
              <option key={p.codigo} value={p.codigo}>
                {p.label}
              </option>
            ))}
          </select>
          {gestao && (
            <select
              className="select prod-select"
              aria-label="Responsável"
              value={filtros.responsavel_id ?? ''}
              onChange={(e) => filtrar({ responsavel_id: e.target.value || null })}
            >
              <option value="">Todos os responsáveis</option>
              {opcoes.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.nome}
                </option>
              ))}
            </select>
          )}
          <div className="seg-control" role="group" aria-label="Divisão regional">
            {(['micro', 'intermediaria'] as const).map((divisao) => (
              <button
                type="button"
                key={divisao}
                className="seg-btn"
                style={{ whiteSpace: 'normal' }}
                aria-pressed={divisao === filtros.divisao}
                onClick={() => {
                  dividir(divisao);
                }}
              >
                {divisao === 'micro' ? '10 microrregiões' : '4 Regiões intermediárias'}
              </button>
            ))}
          </div>
        </div>
      </div>
      {erro ? (
        <ProducaoErro
          mensagem="Não foi possível carregar a produção por região."
          onRetry={() => filtrar({})}
        />
      ) : !dados ? (
        <ProducaoSkeleton />
      ) : vazio ? (
        <ProducaoVazio
          titulo="Sem produção nesta referência"
          descricao="Experimente outra referência ou altere os filtros."
          mostrarCtaImportar={gestao && !refs.length}
        />
      ) : (
        <>
          {atualizando && <p role="status">Atualizando regiões…</p>}
          <Indicadores
            key={JSON.stringify([
              dados.referencia,
              dados.periodo,
              dados.produto,
              dados.divisao,
              dados.kpis,
            ])}
            kpis={dados.kpis}
          />
          <div className="prod-grid tabular" aria-busy={atualizando} inert={atualizando}>
            <Grafico dados={dados} />
            <Alertas corretores={dados.corretores} />
            {dados.responsaveis.length > 0 && (
              <section className="col-12">
                <h2 className="chart-card-title" style={{ marginBottom: 10 }}>
                  Produção por responsável
                </h2>
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 190px), 1fr))',
                    gap: 12,
                  }}
                >
                  {dados.responsaveis.map((r) => (
                    <article key={r.id} className="kpi-card">
                      <div className="chart-legend-item">
                        <span className="chart-legend-swatch" style={{ backgroundColor: r.cor }} />
                        {r.nome}
                      </div>
                      <strong>{moeda(r.realizado)}</strong>
                      <div className="kpi-sub">Corretores · {r.n_corretores}</div>
                    </article>
                  ))}
                </div>
              </section>
            )}
            <div className="col-12 mapa-ranking">
              <RankingCorretoras
                dados={dados}
                busca={busca}
                setBusca={setBusca}
                selecionada={selecionada?.id ?? null}
                selecionar={selecionarNoMapa}
              />
              <MapaCorretoras
                dados={dados}
                selecionada={selecionada}
                selecionar={selecionarNoMapa}
                mapa3d={
                  typeof WebGL2RenderingContext === 'undefined' ? (
                    <SemMapa />
                  ) : (
                    <Suspense fallback={<p role="status">Carregando mapa…</p>}>
                      <Mapa
                        dados={dados}
                        busca={busca}
                        interacao={interacao}
                        fixa={fixa}
                        fixar={setFixa}
                        dividir={dividir}
                      />
                    </Suspense>
                  )
                }
              />
            </div>
            <Ranking regioes={dados.regioes} interacao={interacao} />
            <Faixas faixas={dados.faixas} gestao={gestao && dados.escopo === 'grupo'} />
          </div>
        </>
      )}
    </AppShell>
  );
}
