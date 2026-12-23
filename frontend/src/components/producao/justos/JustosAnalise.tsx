import { useMemo, type ReactNode } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { formatarData } from '../../../utils/documentos';
import {
  formatarEixoCurto,
  formatarInteiro,
  formatarMoeda,
  formatarPctPontos,
} from '../../../utils/producaoFormat';
import { buildAxisStyle, buildTooltipStyle, getChartPalette } from '../chartTheme';
import { EChart } from '../EChart';
import { mesAno, mesMenos, MINIMO_DIAS_UTEIS, type Analise, type Totais } from './contas';
import { Variacao } from './JustosVisaoGeral';

const dinheiro = (centavos: number | null) => formatarMoeda(centavos === null ? null : centavos / 100);

function Cartao({ rotulo, valor, children, destaque = false }: {
  rotulo: string; valor: string; children: ReactNode; destaque?: boolean;
}) {
  return (
    <article className={destaque ? 'kpi-card kpi-hero' : 'kpi-card'}>
      <div className="kpi-label">{rotulo}</div>
      <div className="kpi-value">{valor}</div>
      <div className="kpi-sub">{children}</div>
    </article>
  );
}

function Acumulado({ analise, acumulado }: {
  analise: Analise; acumulado: NonNullable<Analise['acumulado']>;
}) {
  const palette = getChartPalette();
  const mes = mesAno(analise.mes);
  const outro = mesAno(mesMenos(analise.mes, 1));
  const option = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    const linha = (name: string, valores: number[], color: string, width: number) => ({
      name,
      type: 'line',
      data: valores.map((v) => v / 100),
      showSymbol: false,
      itemStyle: { color },
      lineStyle: { color, width },
    });
    return {
      animationDuration: 300,
      grid: { left: 8, right: 16, top: 12, bottom: 24, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        axisPointer: { type: 'line' },
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: {
        type: 'category',
        boundaryGap: false,
        data: Array.from({ length: 31 }, (_, i) => `${i + 1}`),
        ...axis,
        name: 'dia do mês',
        nameLocation: 'middle',
        nameGap: 22,
        nameTextStyle: { color: palette.fg3, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        ...axis,
        axisLabel: { ...axis.axisLabel, formatter: (v: number) => formatarEixoCurto(v) },
      },
      series: [
        ...(acumulado.anterior ? [linha(outro, acumulado.anterior, palette.base, 2)] : []),
        linha(mes, acumulado.atual, palette.auto, 3),
      ],
    };
  }, [palette, acumulado, mes, outro]);
  return (
    <section className="chart-card col-7">
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title">Acumulado dia a dia</h2>
          <p className="chart-card-sub">Quanto o mês já somou em cada dia</p>
        </div>
        <div className="chart-legend">
          <span className="chart-legend-item">
            <span className="chart-legend-swatch" style={{ background: 'var(--s-auto)' }} aria-hidden="true" />
            <span>{mes}</span>
          </span>
          {acumulado.anterior ? (
            <span className="chart-legend-item">
              <span className="chart-legend-swatch" style={{ background: 'var(--s-base)' }} aria-hidden="true" />
              <span>{outro}</span>
            </span>
          ) : null}
        </div>
      </div>
      <EChart
        option={option}
        ariaLabel={`Acumulado de ${mes} até o dia ${analise.dia}: ${dinheiro(analise.noMes.producao)}${acumulado.anterior ? `, com a linha de ${outro}` : ''}.`}
        height={280}
      />
    </section>
  );
}

function DiaDaSemana({ analise }: { analise: Analise }) {
  const palette = getChartPalette();
  const { semana } = analise;
  const option = useMemo<EChartsCoreOption>(() => {
    const axis = buildAxisStyle(palette);
    return {
      animationDuration: 300,
      grid: { left: 8, right: 8, top: 26, bottom: 6, containLabel: true },
      tooltip: {
        ...buildTooltipStyle(palette, 'axis'),
        valueFormatter: (v: unknown) => (typeof v === 'number' ? formatarMoeda(v) : '—'),
      },
      xAxis: { type: 'category', data: semana.map((s) => s.nome.slice(0, 3)), ...axis },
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
          data: semana.map((s) => s.valor / 100),
          itemStyle: { color: palette.auto, borderRadius: [4, 4, 0, 0] },
          label: {
            show: window.innerWidth > 640,
            position: 'top',
            color: palette.fg3,
            fontSize: 11,
            formatter: (q: { value: number }) => formatarEixoCurto(q.value),
          },
        },
      ],
    };
  }, [palette, semana]);
  return (
    <section className="chart-card col-5">
      <div>
        <h2 className="chart-card-title">Produção por dia da semana</h2>
        <p className="chart-card-sub">Soma de {analise.mes.slice(0, 4)}, pela data de emissão</p>
      </div>
      <EChart
        option={option}
        ariaLabel={`Produção de ${analise.mes.slice(0, 4)} por dia da semana: ${semana.map((s) => `${s.nome} ${dinheiro(s.valor)}`).join(', ')}.`}
        height={280}
      />
    </section>
  );
}

function MesEAno({ analise, comissaoVisivel }: { analise: Analise; comissaoVisivel: boolean }) {
  const { noMes, noAno } = analise;
  const pct = (v: number | null) => (v === null ? '' : ` (${formatarPctPontos(v)})`);
  const comissao = (t: Totais) =>
    t.comissao === null
      ? 'Não informada'
      : `${dinheiro(t.comissao)}${pct(t.comissaoPct)}${t.comissaoProvisoria ? ' · provisória' : ''}`;
  const temAjustes = noMes.ajustes !== 0 || noAno.ajustes !== 0;
  const linhas: [string, (t: Totais) => string][] = [
    ['Apólices emitidas', (t) => formatarInteiro(t.apolices)],
    ['Prêmio médio por apólice', (t) => dinheiro(t.premioMedio)],
    ['Prêmio emitido', (t) => dinheiro(t.premio)],
  ];
  if (temAjustes) {
    linhas.push(['Ajustes e cancelamentos', (t) => `${dinheiro(t.ajustes)}${pct(t.ajustesPct)}`]);
  }
  if (comissaoVisivel) linhas.push(['Comissão', comissao]);
  return (
    <section className="chart-card col-12">
      <div>
        <h2 className="chart-card-title">Mês e ano lado a lado</h2>
        <p className="chart-card-sub">Percentuais sobre o prêmio emitido</p>
      </div>
      <table className="data-table just-compacta">
        <caption className="sr-only">
          Apólices, prêmio{temAjustes ? ', ajustes' : ''}{comissaoVisivel ? ' e comissão' : ''} no mês e no ano
        </caption>
        <thead>
          <tr>
            <th scope="col"><span className="sr-only">Indicador</span></th>
            <th scope="col" className="num-col">{mesAno(analise.mes)}</th>
            <th scope="col" className="num-col">{analise.mes.slice(0, 4)}</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(([rotulo, valor]) => (
            <tr key={rotulo}>
              <th scope="row">{rotulo}</th>
              <td className="num-col">{valor(noMes)}</td>
              <td className="num-col">{valor(noAno)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function JustosAnalise({ analise, comissaoVisivel }: { analise: Analise; comissaoVisivel: boolean }) {
  const { comparacao, media, melhorDia, melhorMes, acumulado } = analise;
  const mes = mesAno(analise.mes);
  return (
    <>
      <section className="kpi-grid just-kpis" aria-label="Ritmo do mês">
        {analise.mesCompleto ? null : (
          <Cartao rotulo={`Projeção de ${mes}`} valor={dinheiro(analise.projecao)} destaque>
            {analise.projecao !== null
              ? `Projeção com ${analise.uteisPassados} de ${analise.uteisDoMes} dias úteis`
              : analise.cedo
                ? `Cedo para projetar: o mês precisa de ${MINIMO_DIAS_UTEIS} dias úteis`
                : 'Sem produção positiva para projetar'}
          </Cartao>
        )}
        {comparacao ? (
          <Cartao
            rotulo={`Até o dia ${comparacao.ateDia}, contra ${mesAno(comparacao.mes)}`}
            valor={comparacao.pct === null ? '—' : formatarPctPontos(comparacao.pct, 1, true)}
          >
            {dinheiro(analise.noMes.producao)} contra {dinheiro(comparacao.anterior)}
          </Cartao>
        ) : null}
        {media ? (
          <Cartao rotulo="Média de 3 meses fechados" valor={dinheiro(media.valor)}>
            {media.pct === null ? null : <><Variacao pct={media.pct} /> · </>}
            {media.diferenca >= 0
              ? `${mes} passou ${dinheiro(media.diferenca)}`
              : `faltam ${dinheiro(-media.diferenca)} em ${mes}`}
          </Cartao>
        ) : null}
        {melhorMes ? (
          <Cartao rotulo={`Melhor mês de ${analise.mes.slice(0, 4)}`} valor={mesAno(melhorMes.mes)}>
            {dinheiro(melhorMes.valor)}
          </Cartao>
        ) : null}
        {melhorDia ? (
          <Cartao rotulo={`Melhor dia de ${analise.mes.slice(0, 4)}`} valor={formatarData(melhorDia.data).slice(0, 5)}>
            {dinheiro(melhorDia.valor)}
          </Cartao>
        ) : null}
      </section>
      <div className="prod-grid">
        {acumulado ? <Acumulado analise={analise} acumulado={acumulado} /> : null}
        {analise.semana.length > 0 ? <DiaDaSemana analise={analise} /> : null}
        <MesEAno analise={analise} comissaoVisivel={comissaoVisivel} />
      </div>
      <p className="chart-note just-rodape">
        Dados até {formatarData(analise.corte)}. Dias úteis contados de segunda a sexta, sem descontar feriados.
      </p>
    </>
  );
}
