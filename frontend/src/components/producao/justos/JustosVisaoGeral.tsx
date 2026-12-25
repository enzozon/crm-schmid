import { useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { apiFetch } from '../../../api/client';
import { reais } from '../../../pages/metas/api';
import { formatarData, formatarDataHora } from '../../../utils/documentos';
import {
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
} from '../../../utils/producaoFormat';
import { IconBarChart, IconChevronDown, IconTrendingUp, IconWarning } from '../../Icons';
import { buildAxisStyle, buildTooltipStyle, getChartPalette } from '../chartTheme';
import { EChart } from '../EChart';
import {
  fimDoMes,
  gerarInsights,
  mesAno,
  mesMenos,
  producaoDe,
  totalizar,
  type Analise,
  type Consulta,
  type Mes,
  type Serie,
} from './contas';
import { seriesApolices } from './graficoApolices';
import { LegendaSeries } from './LegendaSeries';
import { usePaleta } from './usePaleta';
import { diaMes, listaMeses, situacao, type Cancelamentos, type Coleta } from './textos';

export function Variacao({ pct }: { pct: number }) {
  if (Math.abs(pct) < 0.05) return <span>= 0%</span>;
  return (
    <span className={pct > 0 ? 'val-up' : 'val-down'}>
      {pct > 0 ? '▲' : '▼'} {formatarPctPontos(Math.abs(pct))}
    </span>
  );
}

/** Uma linha: o que vale, de quando é e até que dia vai. */
function Situacao({ consulta, serie, ultimaColeta }: {
  consulta: Consulta; serie: Serie; ultimaColeta: string | null;
}) {
  const { vigente } = consulta;
  const selo = situacao(consulta);
  const bloqueios = vigente?.origem === 'arquivo' ? vigente.pacote.blockers : null;
  const parciais = consulta.oficial.filter((o) => o.aberta && o.corte < fimDoMes(o.mes.month));
  const quando = ultimaColeta ?? vigente?.importado_em;
  return (
    <div className="just-situacao">
      <p className="just-situacao-linha">
        <span className={selo.classe}>
          <span className="badge-dot" aria-hidden="true" />
          {selo.texto}
        </span>
        <span>
          {quando
            ? `${vigente?.origem === 'arquivo' ? 'Arquivo importado em' : 'Última coleta:'} ${formatarDataHora(quando)}`
            : 'Só os meses publicados'}
          {' · '}dados até {formatarData(serie.corte)}
        </span>
      </p>
      {vigente && vigente.competencias_pendentes.length > 0 ? (
        <p className="chart-note" role="status">
          {vigente.competencias_publicadas.length > 0
            ? `Nas Metas: ${listaMeses(vigente.competencias_publicadas)}. Em conferência, ainda sem contar para a meta: ${listaMeses(vigente.competencias_pendentes)}.`
            : 'Valores em conferência: ainda não contam para a meta.'}
        </p>
      ) : null}
      {parciais.map((o) => (
        <p key={o.mes.month} className="chart-note" role="status">
          {mesAno(o.mes.month)} está nas Metas só até {formatarData(o.corte)}. O mês fecha na
          primeira coleta conferida a partir do primeiro dia útil do mês seguinte.
        </p>
      ))}
      {bloqueios && Object.values(bloqueios).some((n) => n > 0) ? (
        <p className="chart-note">
          Pendências do arquivo: {bloqueios.documents} documentos, {bloqueios.unlinked_movements}{' '}
          movimentos sem vínculo, {bloqueios.source_absences} ausências na fonte e{' '}
          {bloqueios.technical_errors} erros técnicos.
        </p>
      ) : null}
    </div>
  );
}

function GraficoMensal({ serie, analise }: { serie: Serie; analise: Analise }) {
  const palette = getChartPalette();
  const meses = useMemo(
    () => serie.meses.filter((m) => m.month > mesMenos(analise.mes, 12)),
    [serie, analise.mes],
  );
  const emAndamento = !analise.mesCompleto;
  const option = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const estreita = window.innerWidth <= 640;
    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 26, bottom: 6, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'category',
        data: meses.map((m) => mesAno(m.month)),
        ...axis,
        axisLabel: {
          ...axis.axisLabel,
          interval: estreita ? 'auto' : 0,
          showMaxLabel: true,
          formatter: (v: string) => v.replace('/', '\n'),
        },
      },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        {
          name: 'Produção',
          type: 'bar',
          barWidth: '52%',
          barMaxWidth: 56,
          data: meses.map((m) => ({
            value: producaoDe(m) / 100,
            label: { opacity: 1 },
            itemStyle: {
              color: palette.auto,
              opacity: emAndamento && m.month === analise.mes ? 0.5 : 1,
              borderRadius: [4, 4, 0, 0],
            },
          })),
          label: {
            show: !estreita,
            position: 'top',
            color: palette.fg3,
            fontSize: 11,
            formatter: (q: { value: number }) => formatarEixoCurto(q.value),
          },
        },
      ],
    };
  }, [palette, meses, emAndamento, analise.mes]);
  return (
    <section className="chart-card col-7">
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title">Produção mês a mês</h2>
          <p className="chart-card-sub">
            {meses.some((m) => m.adjustment_cents !== 0)
              ? 'Prêmio emitido, já com os ajustes'
              : 'Prêmio emitido, sem descontos no período'}
          </p>
        </div>
        {emAndamento ? (
          <div className="chart-legend">
            <span className="chart-legend-item">
              <span className="chart-legend-swatch" style={{ background: 'var(--s-auto)' }} aria-hidden="true" />
              <span>Mês completo</span>
            </span>
            <span className="chart-legend-item">
              <span
                className="chart-legend-swatch"
                style={{ background: 'var(--s-auto)', opacity: 0.5 }}
                aria-hidden="true"
              />
              <span>Até {diaMes(serie.corte)}</span>
            </span>
          </div>
        ) : null}
      </div>
      <EChart
        option={option}
        ariaLabel={`Produção da Justos por mês, de ${mesAno(meses[0]?.month ?? analise.mes)} a ${mesAno(analise.mes)}. Os valores estão na tabela abaixo.`}
        height={260}
      />
    </section>
  );
}

function Comissao({ centavos, provisoria }: { centavos: number | null; provisoria: boolean }) {
  return (
    <>
      {centavos === null ? 'Não informada' : reais(centavos)}
      {provisoria ? ' · provisória' : ''}
    </>
  );
}

/** Uma tabela só: o que a coleta leu e, ao lado, o que conta nas Metas. */
function TabelaMeses({ consulta, serie }: { consulta: Consulta; serie: Serie }) {
  const { vigente, oficial, comissao_visivel: comissao } = consulta;
  const [periodo, setPeriodo] = useState('');
  const porMes = new Map<string, Mes>(oficial.map((o) => [o.mes.month, o.mes]));
  serie.meses.forEach((m) => porMes.set(m.month, m));
  const todos = [...porMes.values()].sort((a, b) => b.month.localeCompare(a.month));
  const anos = [...new Set(todos.map((m) => m.month.slice(0, 4)))];
  const meses = periodo ? todos.filter((m) => m.month.startsWith(periodo)) : todos.slice(0, 12);
  const total = totalizar(meses);
  const nasMetas = new Map(oficial.map((o) => [o.mes.month, o]));
  const situacaoMes = (mes: string) => {
    const o = nasMetas.get(mes);
    if (o) {
      const novo = vigente?.competencias_pendentes.includes(mes) ? ' · há leitura nova' : '';
      return o.aberta ? `Aberta, até ${diaMes(o.corte)}${novo}` : 'Fechada';
    }
    return vigente?.competencias_pendentes.includes(mes) ? 'Em conferência' : 'Fora das Metas';
  };
  const temAjustes = meses.some((m) => m.adjustment_cents !== 0);
  return (
    <details className="surface-card just-recolhida">
      <summary>
        <span className="chart-card-title">Tabela dos meses</span>
        <span className="chart-card-sub">
          {temAjustes ? 'Produção, ajustes e o que está nas Metas' : 'Produção e o que está nas Metas'}
        </span>
        <span className="just-seta" aria-hidden="true">{IconChevronDown}</span>
      </summary>
      <div className="just-recolhida-corpo">
        <p className="chart-note">
          <strong>Nas Metas</strong> é o valor que conta para a meta. <strong>Produção</strong> é o{' '}
          {temAjustes
            ? 'que a última leitura trouxe, já com os ajustes.'
            : 'prêmio emitido na última leitura, sem descontos no período.'}
          {vigente && vigente.competencias_fora.length > 0
            ? ` Meses fechados que esta leitura não altera: ${listaMeses(vigente.competencias_fora)}.`
            : ''}
        </p>
        {anos.length > 1 ? (
          <label className="field just-ano">
            <span className="field-label">Período</span>
            <select className="select select-compact" value={periodo} onChange={(e) => setPeriodo(e.target.value)}>
              <option value="">Últimos 12 meses</option>
              {anos.map((a) => <option key={a}>{a}</option>)}
            </select>
          </label>
        ) : null}
        {/* A rolagem fica na caixa da tabela e precisa de foco para o teclado. */}
        <div className="table-wrap table-scroll" role="region" aria-label="Meses da Justos" tabIndex={0}>
          <table className="data-table">
            <caption className="sr-only">Produção da Justos por mês e valor publicado nas Metas</caption>
            <thead>
              <tr>
                <th scope="col">Mês</th>
                <th scope="col">Situação</th>
                <th scope="col" className="num-col">Nas Metas</th>
                <th scope="col" className="num-col">Produção</th>
                <th scope="col" className="num-col">Prêmio emitido</th>
                {temAjustes ? <th scope="col" className="num-col">Ajustes</th> : null}
                <th scope="col" className="num-col">Movimentação</th>
                {comissao ? <th scope="col" className="num-col">Comissão</th> : null}
              </tr>
            </thead>
            <tbody>
              {meses.map((m) => {
                const o = nasMetas.get(m.month);
                return (
                  <tr key={m.month}>
                    <th scope="row">{mesAno(m.month)}</th>
                    <td>{situacaoMes(m.month)}</td>
                    <td className="num-col"><strong>{o ? reais(producaoDe(o.mes)) : '—'}</strong></td>
                    <td className="num-col">{reais(producaoDe(m))}</td>
                    <td className="num-col">{reais(m.premium_cents)}</td>
                    {temAjustes ? <td className="num-col">{reais(m.adjustment_cents)}</td> : null}
                    <td className="num-col">{reais(m.movement_cents)}</td>
                    {comissao ? (
                      <td className="num-col">
                        <Comissao centavos={m.commission_panel_cents} provisoria={m.commission_provisional} />
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">Total</th>
                <td />
                <td className="num-col">
                  {reais(meses.reduce((s, m) => {
                    const o = nasMetas.get(m.month);
                    return s + (o ? producaoDe(o.mes) : 0);
                  }, 0))}
                </td>
                <td className="num-col">{reais(total.producao)}</td>
                <td className="num-col">{reais(total.premio)}</td>
                {temAjustes ? <td className="num-col">{reais(total.ajustes)}</td> : null}
                <td className="num-col">{reais(meses.reduce((s, m) => s + m.movement_cents, 0))}</td>
                {comissao ? (
                  <td className="num-col">
                    <Comissao centavos={total.comissao} provisoria={total.comissaoProvisoria} />
                  </td>
                ) : null}
              </tr>
            </tfoot>
          </table>
        </div>
        <p className="chart-note">
          Movimentação {comissao ? 'e comissão são indicadores à parte' : 'é um indicador à parte'} e não
          entra{comissao ? 'm' : ''} na produção.
          {comissao && meses.some((m) => m.commission_csv_cents === null)
            ? ' Detalhamento de comissão não informado em um ou mais meses; vale o total do painel.'
            : ''}
        </p>
      </div>
    </details>
  );
}

function EvolucaoApolices({ meses, incompleto }: { meses: Cancelamentos['meses']; incompleto: string | null }) {
  const palette = usePaleta();
  const estreita = window.innerWidth <= 640;
  const axis = buildAxisStyle(palette);
  const option: EChartsCoreOption = {
    animationDuration: 300,
    grid: { left: 8, right: 8, top: 12, bottom: 6, containLabel: true },
    tooltip: {
      ...buildTooltipStyle(palette, 'axis'),
      valueFormatter: (v: unknown) => (typeof v === 'number' ? reais(v) : '—'),
    },
    xAxis: {
      ...axis,
      type: 'category',
      data: meses.map((m) => mesAno(m.competencia)),
      axisLabel: {
        ...axis.axisLabel,
        interval: estreita ? 'auto' : 0,
        showMaxLabel: true,
        // Sem isto "incompleto", sempre no último mês, sai cortado em tela estreita.
        alignMaxLabel: estreita ? 'right' : undefined,
        formatter: (v: string) => `${v.slice(0, 3)}\n${incompleto === v ? 'incompleto' : v.slice(4)}`,
      },
    },
    yAxis: {
      ...axis,
      type: 'value',
      axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v / 100) },
    },
    series: [
      { name: 'Emitida', type: 'bar', barMaxWidth: 18, itemStyle: { color: palette.auto }, data: meses.map((m) => m.emitida_centavos) },
      ...seriesApolices(palette, meses.map((m) => m.cancelada_centavos), meses.map((m) => m.liquida_centavos)),
    ],
  };
  return (
    <>
      <LegendaSeries itens={[['Emitida', 'var(--s-auto)'], ['Cancelada', 'var(--s-res)'], ['Líquida', 'var(--text-primary)', true]]} />
      <EChart
        option={option}
        height={240}
        ariaLabel={`Emitida, cancelada e líquida por mês. ${meses.map((m) => `${mesAno(m.competencia)}: emitida ${reais(m.emitida_centavos)}, cancelada ${reais(m.cancelada_centavos)}, líquida ${reais(m.liquida_centavos)}`).join('; ')}.`}
      />
    </>
  );
}

/** Emitida, cancelada e líquida do mês e do ano, conferidas apólice por apólice. */
function BlocoCancelamentos({ mes, coletadoEm, incompleto }: { mes: string; coletadoEm: string; incompleto: boolean }) {
  const ano = mes.slice(0, 4);
  const [lido, setLido] = useState<Cancelamentos | null>(null);
  const [falhou, setFalhou] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    apiFetch(`/justos/cancelamentos?ano=${ano}`, { signal: c.signal })
      .then(async (r) => { setLido(await r.json() as Cancelamentos); setFalhou(false); })
      .catch(() => { if (!c.signal.aborted) setFalhou(true); });
    return () => c.abort();
  }, [ano, coletadoEm]);
  if (falhou) {
    return <p className="chart-note" role="status">Não foi possível ler os cancelamentos. Recarregue a página.</p>;
  }
  if (!lido) return null;
  if (!lido.atualizado_em) {
    return <p className="chart-note">Cancelamentos ainda não conferidos: a produção pode incluir apólice cancelada.</p>;
  }
  const doMes = lido.meses.find((m) => m.competencia === mes);
  const evolucao = lido.meses
    .filter((m) => m.competencia <= mes)
    .sort((a, b) => a.competencia.localeCompare(b.competencia));
  const linhas = [
    { nome: mesAno(mes), emitida: doMes?.emitida_centavos ?? 0, cancelada: doMes?.cancelada_centavos ?? 0, liquida: doMes?.liquida_centavos ?? 0 },
    { nome: `Ano de ${ano}`, emitida: lido.emitida_centavos, cancelada: lido.cancelada_centavos, liquida: lido.liquida_centavos },
  ];
  return (
    <section className="chart-card just-canc" aria-label="Emitida, cancelada e líquida">
      <h2 className="chart-card-title">Emitida, cancelada e líquida</h2>
      <table role="table" className="data-table just-destaque tabela-bloco-movel">
        <caption className="sr-only">Produção emitida, cancelada e líquida da Justos</caption>
        <thead role="rowgroup">
          <tr role="row">
            <th scope="col">Período</th>
            <th scope="col" className="num-col">Emitida</th>
            <th scope="col" className="num-col">Cancelada</th>
            <th scope="col" className="num-col">Líquida</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {linhas.map((l) => (
            <tr role="row" key={l.nome}>
              <th scope="row">{l.nome}</th>
              <td role="cell" className="num-col" data-rotulo="Emitida">{reais(l.emitida)}</td>
              <td role="cell" className="num-col" data-rotulo="Cancelada">{reais(l.cancelada)}</td>
              <td role="cell" className="num-col" data-rotulo="Líquida"><strong>{reais(l.liquida)}</strong></td>
            </tr>
          ))}
        </tbody>
      </table>
      {evolucao.length > 0 ? (
        <EvolucaoApolices meses={evolucao} incompleto={incompleto ? mesAno(mes) : null} />
      ) : null}
      <p className="chart-note">
        O cancelamento entra no mês em que aparece. As Metas só descontam apólice que já contou em mês
        publicado. Conferido em {formatarDataHora(lido.atualizado_em)}.
        {lido.a_conferir > 0
          ? ` A conferir no ano, sem desconto estimado: ${formatarInteiro(lido.a_conferir)} ${lido.a_conferir === 1 ? 'apólice' : 'apólices'}.`
          : ''}
      </p>
    </section>
  );
}

export function JustosVisaoGeral({ consulta, serie, analise, coleta, publicar }: {
  consulta: Consulta; serie: Serie; analise: Analise; coleta: Coleta | null;
  /** Publicar nas Metas, quando há o que publicar. */
  publicar?: { meses: string[]; reativa: boolean; bloqueio: string | null; ocupado: boolean; acao: () => void };
}) {
  const { noMes, noAno, comparacao } = analise;
  const mes = mesAno(analise.mes);
  const insights = gerarInsights(analise);
  return (
    <>
      <Situacao consulta={consulta} serie={serie} ultimaColeta={coleta?.ultima_coleta_em ?? null} />
      {coleta?.falha ? (
        <div className="alert alert-warn just-aviso" role="alert">
          {IconWarning}
          <span>
            {coleta.ultima_tentativa_em ? `Tentativa de ${formatarDataHora(coleta.ultima_tentativa_em)}: ` : ''}
            {coleta.falha} Os números abaixo são da última leitura que deu certo.
          </span>
        </div>
      ) : null}
      {coleta?.apolices_falha ? (
        <div className="alert alert-warn just-aviso" role="alert">
          {IconWarning}
          <span>{coleta.apolices_falha}</span>
        </div>
      ) : null}
      {coleta?.fechamento_pendente ? (
        <div className="alert alert-warn just-aviso" role="status">
          {IconWarning}
          <span>
            Em aberto até uma coleta conferida: {listaMeses(coleta.fechamento_pendente.competencias)}.{' '}
            {coleta.fechamento_pendente.motivo}
          </span>
        </div>
      ) : null}
      {publicar ? (
        <section className="just-publicar" aria-label="Publicar nas Metas">
          <div>
            <h2 className="just-publicar-titulo">
              {publicar.meses.length > 0
                ? `Falta publicar nas Metas: ${listaMeses(publicar.meses)}`
                : 'Atualização automática das Metas suspensa'}
            </h2>
            <p className="chart-card-sub">
              {publicar.bloqueio ?? 'Mês com lançamento manual ou publicado para outro titular fica de fora.'}
              {publicar.reativa ? ' Publicar também liga a atualização automática das próximas coletas.' : ''}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={publicar.ocupado || publicar.bloqueio !== null}
            onClick={publicar.acao}
          >
            Publicar nas Metas
          </button>
        </section>
      ) : null}

      <section className="kpi-grid just-kpis" aria-label="Indicadores principais">
        <article className="kpi-card kpi-hero">
          <div className="kpi-label">Produção em {mes}</div>
          <div className="kpi-value">{formatarMoeda(noMes.producao / 100)}</div>
          <div className="kpi-sub">
            {comparacao?.pct != null ? (
              <>
                <Variacao pct={comparacao.pct} /> contra {mesAno(comparacao.mes)}, até o dia {comparacao.ateDia}
              </>
            ) : (
              `Até ${formatarData(analise.corte)}`
            )}
          </div>
        </article>
        <article className="kpi-card">
          <div className="kpi-label">Produção em {mes.slice(4)}</div>
          <div className="kpi-value">{formatarMoeda(noAno.producao / 100)}</div>
          <div className="kpi-sub">Acumulado até {mes}</div>
        </article>
        {consulta.comissao_visivel ? (
          <article className="kpi-card">
            <div className="kpi-label">Comissão em {mes}</div>
            <div className="kpi-value">
              {noMes.comissao === null ? '—' : formatarMoeda(noMes.comissao / 100)}
            </div>
            <div className="kpi-sub">
              {noMes.comissao === null ? 'Não informada' : noMes.comissaoProvisoria ? 'Provisória' : 'Confirmada'}
              {noAno.comissao === null ? '' : ` · no ano ${formatarMoeda(noAno.comissao / 100)}`}
            </div>
          </article>
        ) : null}
        <article className="kpi-card">
          <div className="kpi-label">Apólices em {mes}</div>
          <div className="kpi-value">{formatarInteiro(noMes.apolices)}</div>
          <div className="kpi-sub">No ano: {formatarInteiro(noAno.apolices)}</div>
        </article>
      </section>

      {consulta.vigente?.origem === 'portal' ? (
        <BlocoCancelamentos mes={analise.mes} coletadoEm={consulta.vigente.importado_em} incompleto={!analise.mesCompleto} />
      ) : null}

      <div className="prod-grid">
        <GraficoMensal serie={serie} analise={analise} />
        <section className="chart-card col-5">
          <div>
            <h2 className="chart-card-title">Insights</h2>
            <p className="chart-card-sub">Calculados com os dados até {formatarData(analise.corte)}</p>
          </div>
          {insights.length > 0 ? (
            <ul className="insights-list">
              {insights.map((i) => (
                <li key={i.codigo} className="insights-item">
                  <span className="insights-badge" aria-hidden="true">
                    {i.codigo === 'comparacao' || i.codigo === 'projecao' ? IconTrendingUp : IconBarChart}
                  </span>
                  <span>{i.texto}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="chart-note">Ainda não há dados suficientes para destacar algo.</p>
          )}
        </section>
      </div>

      <TabelaMeses consulta={consulta} serie={serie} />
    </>
  );
}
