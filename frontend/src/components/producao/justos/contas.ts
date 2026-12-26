import type { MesCorretoraJustos } from '../../../api/justos';
import type { components } from '../../../api/schema';
import { formatarData } from '../../../utils/documentos';
import { formatarCompetencia, formatarMoeda, formatarPctPontos } from '../../../utils/producaoFormat';

export type Consulta = components['schemas']['ConsultaJustos'];
export type Mes = components['schemas']['MesJustos'];
export type Dia = components['schemas']['DiaJustos'];

/** Dias úteis exigidos no mês antes de comparar ou projetar (spec 050, regra 11). */
export const MINIMO_DIAS_UTEIS = 3;

const DIA_SEMANA = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'] as const;

export const mesAno = (iso: string): string =>
  `${formatarCompetencia(iso).slice(0, 3)}/${iso.slice(0, 4)}`;

/** Produção é o prêmio emitido já com os ajustes. */
export const producaoDe = (v: { premium_cents: number; adjustment_cents: number }): number =>
  v.premium_cents + v.adjustment_cents;

export const dinheiro = (centavos: number) => formatarMoeda(centavos / 100);
const somar = <T,>(itens: T[], valor: (item: T) => number) =>
  itens.reduce((s, item) => s + valor(item), 0);

/** Percentual só para exibir. Base zero ou negativa não gera percentual. */
export const percentual = (parte: number, base: number): number | null =>
  base > 0 ? (parte / base) * 100 : null;

const dataDe = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);

export function mesMenos(mes: string, n: number): string {
  const d = dataDe(`${mes.slice(0, 7)}-01`);
  d.setUTCMonth(d.getUTCMonth() - n);
  return d.toISOString().slice(0, 10);
}

export function fimDoMes(mes: string): string {
  const d = dataDe(mesMenos(mes, -1));
  d.setUTCDate(0);
  return d.toISOString().slice(0, 10);
}

/** Segunda a sexta do dia 1 até `ate`. A API não expõe os feriados ao navegador. */
export function diasUteisAte(ate: string): number {
  const d = dataDe(ate);
  let n = 0;
  for (let dia = d.getUTCDate(); dia >= 1; dia -= 1) {
    d.setUTCDate(dia);
    if (d.getUTCDay() % 6 !== 0) n += 1;
  }
  return n;
}

export interface Serie {
  /** Último dia lido. O mês da tela é o desta data, não o do relógio. */
  corte: string;
  /** Primeiro dia lido; nulo quando só há os totais publicados, sem os dias. */
  inicio: string | null;
  dias: Dia[];
  meses: Mes[];
}

/** Meses da última coleta, completados pelos publicados que ela não traz. */
export function montarSerie(consulta: Consulta): Serie | null {
  const pacote = consulta.vigente?.pacote;
  const lidos = new Set(pacote?.months.map((m) => m.month));
  const publicados = consulta.oficial.filter(
    (o) => !lidos.has(o.mes.month) && (!pacote || o.mes.month < pacote.end),
  );
  const meses = [...(pacote?.months ?? []), ...publicados.map((o) => o.mes)].sort((a, b) =>
    a.month.localeCompare(b.month),
  );
  const ultimo = meses[meses.length - 1];
  if (!ultimo) return null;
  return {
    corte: pacote?.end ?? publicados.find((o) => o.mes === ultimo)?.corte ?? ultimo.month,
    inicio: pacote?.start ?? null,
    dias: [...(pacote?.days ?? [])].sort((a, b) => a.date.localeCompare(b.date)),
    meses,
  };
}

export interface Totais {
  producao: number;
  premio: number;
  ajustes: number;
  apolices: number;
  premioMedio: number | null;
  ajustesPct: number | null;
  comissao: number | null;
  comissaoPct: number | null;
  comissaoProvisoria: boolean;
}

export function totalizar(meses: Mes[]): Totais {
  const premio = somar(meses, (m) => m.premium_cents);
  const ajustes = somar(meses, (m) => m.adjustment_cents);
  const apolices = somar(meses, (m) => m.documents);
  const comissao = meses.some((m) => m.commission_panel_cents === null)
    ? null
    : somar(meses, (m) => m.commission_panel_cents ?? 0);
  return {
    producao: premio + ajustes,
    premio,
    ajustes,
    apolices,
    premioMedio: apolices > 0 ? Math.round(premio / apolices) : null,
    ajustesPct: percentual(ajustes, premio),
    comissao,
    comissaoPct: comissao === null ? null : percentual(comissao, premio),
    comissaoProvisoria: meses.some((m) => m.commission_provisional),
  };
}

export interface Analise {
  mes: string;
  corte: string;
  dia: number;
  noMes: Totais;
  noAno: Totais;
  uteisPassados: number;
  uteisDoMes: number;
  cedo: boolean;
  mesCompleto: boolean;
  comparacao: { mes: string; ateDia: number; anterior: number; pct: number | null } | null;
  projecao: number | null;
  /** Acumulado por dia do mês (posição 0 = dia 1). */
  acumulado: { atual: number[]; anterior: number[] | null } | null;
  semana: { nome: string; valor: number; apolices: number }[];
  melhorDia: { data: string; valor: number } | null;
  melhorDiaDoMes: { data: string; valor: number; pct: number | null } | null;
  melhorMes: { mes: string; valor: number } | null;
  media: { valor: number; de: string; ate: string; diferenca: number; pct: number | null } | null;
}

function acumular(dias: Dia[], mes: string, ateDia: number): number[] {
  const porDia = new Map(dias.map((d) => [d.date, producaoDe(d)]));
  let soma = 0;
  return Array.from({ length: ateDia }, (_, i) => {
    soma += porDia.get(`${mes.slice(0, 7)}-${String(i + 1).padStart(2, '0')}`) ?? 0;
    return soma;
  });
}

function maior<T>(itens: T[], valor: (item: T) => number): T | null {
  const melhor = itens.reduce<T | null>(
    (m, item) => (m === null || valor(item) > valor(m) ? item : m),
    null,
  );
  return melhor !== null && valor(melhor) > 0 ? melhor : null;
}

export function analisar(serie: Serie): Analise {
  const { corte, dias, meses, inicio } = serie;
  const mes = `${corte.slice(0, 7)}-01`;
  const dia = Number(corte.slice(8, 10));
  const doAno = meses.filter((m) => m.month.slice(0, 4) === mes.slice(0, 4));
  const noMes = totalizar(meses.filter((m) => m.month === mes));
  const uteisPassados = diasUteisAte(corte);
  const uteisDoMes = diasUteisAte(fimDoMes(mes));
  const cedo = uteisPassados < MINIMO_DIAS_UTEIS;
  const mesCompleto = corte >= fimDoMes(mes);

  const anterior = mesMenos(mes, 1);
  const ultimoAnterior = Number(fimDoMes(anterior).slice(8, 10));
  const linhaAnterior =
    inicio !== null && inicio <= anterior ? acumular(dias, anterior, ultimoAnterior) : null;
  const ateDia = Math.min(dia, ultimoAnterior);
  const baseAnterior = linhaAnterior?.[ateDia - 1] ?? 0;

  const diasDoAno = dias.filter((d) => d.date.slice(0, 4) === mes.slice(0, 4));
  const semana = [1, 2, 3, 4, 5, 6, 0]
    .map((n) => {
      const itens = diasDoAno.filter((d) => dataDe(d.date).getUTCDay() === n);
      return {
        n,
        nome: DIA_SEMANA[n]!,
        valor: somar(itens, producaoDe),
        apolices: somar(itens, (d) => d.documents),
      };
    })
    .filter((s) => s.n % 6 !== 0 || s.valor !== 0 || s.apolices > 0)
    .map(({ nome, valor, apolices }) => ({ nome, valor, apolices }));

  // Mês em que a leitura começou no meio não serve de base para a média.
  const parcial = inicio !== null && inicio.slice(8, 10) !== '01' ? `${inicio.slice(0, 7)}-01` : null;
  const tres = [3, 2, 1]
    .map((n) => meses.find((m) => m.month === mesMenos(mes, n) && m.month !== parcial))
    .filter((m) => m !== undefined);
  const valorMedia = tres.length === 3 ? Math.round(somar(tres, producaoDe) / 3) : null;

  const melhorDia = maior(diasDoAno, producaoDe);
  const melhorDiaDoMes = maior(dias.filter((d) => d.date >= mes), producaoDe);
  const melhorMes = doAno.length > 1 ? maior(doAno, producaoDe) : null;

  return {
    mes,
    corte,
    dia,
    noMes,
    noAno: totalizar(doAno),
    uteisPassados,
    uteisDoMes,
    cedo,
    mesCompleto,
    comparacao:
      cedo || linhaAnterior === null
        ? null
        : {
            mes: anterior,
            ateDia,
            anterior: baseAnterior,
            pct: percentual(noMes.producao - baseAnterior, baseAnterior),
          },
    projecao:
      cedo || mesCompleto || noMes.producao <= 0
        ? null
        : Math.round((noMes.producao * uteisDoMes) / uteisPassados),
    acumulado:
      inicio === null ? null : { atual: acumular(dias, mes, dia), anterior: linhaAnterior },
    semana: dias.length > 0 ? semana : [],
    melhorDia: melhorDia && { data: melhorDia.date, valor: producaoDe(melhorDia) },
    melhorDiaDoMes: melhorDiaDoMes && {
      data: melhorDiaDoMes.date,
      valor: producaoDe(melhorDiaDoMes),
      pct: percentual(producaoDe(melhorDiaDoMes), noMes.producao),
    },
    melhorMes: melhorMes && { mes: melhorMes.month, valor: producaoDe(melhorMes) },
    media:
      valorMedia === null
        ? null
        : {
            valor: valorMedia,
            de: mesMenos(mes, 3),
            ate: anterior,
            diferenca: noMes.producao - valorMedia,
            pct: percentual(noMes.producao - valorMedia, valorMedia),
          },
  };
}

export interface Insight {
  codigo: 'comparacao' | 'projecao' | 'dia_unico' | 'media' | 'ajustes' | 'melhor_mes' | 'semana';
  texto: string;
}

/** Até 5 frases por regra fixa, da mais para a menos urgente. Sem dado suficiente, sem frase. */
export function gerarInsights(a: Analise): Insight[] {
  const saida: Insight[] = [];
  const mes = mesAno(a.mes);
  const pct = (v: number) => formatarPctPontos(Math.abs(v), 0);

  if (a.comparacao?.pct != null) {
    const { ateDia, anterior, pct: variacao } = a.comparacao;
    const outro = mesAno(a.comparacao.mes);
    const valores = `${dinheiro(a.noMes.producao)} contra ${dinheiro(anterior)}`;
    saida.push({
      codigo: 'comparacao',
      texto:
        Math.abs(variacao) < 0.5
          ? `Até o dia ${ateDia}, ${mes} está no mesmo nível de ${outro}: ${valores}.`
          : `Até o dia ${ateDia}, ${mes} está ${pct(variacao)} ${variacao > 0 ? 'acima' : 'abaixo'} de ${outro}: ${valores}.`,
    });
  }
  if (a.projecao !== null) {
    saida.push({
      codigo: 'projecao',
      texto: `Projeção: no ritmo atual, ${mes} fecha em ${dinheiro(a.projecao)}.`,
    });
  }
  const unico = a.melhorDiaDoMes;
  if (!a.cedo && unico?.pct != null && unico.pct >= 20 && unico.pct <= 100) {
    saida.push({
      codigo: 'dia_unico',
      texto: `Um único dia respondeu por ${pct(unico.pct)} de ${mes}: ${formatarData(unico.data)}, com ${dinheiro(unico.valor)}.`,
    });
  }
  if (a.media && a.media.valor > 0 && !a.cedo) {
    const base = `a média de ${mesAno(a.media.de)} a ${mesAno(a.media.ate)} (${dinheiro(a.media.valor)})`;
    saida.push({
      codigo: 'media',
      texto:
        a.media.diferenca >= 0
          ? `${mes} já alcançou ${base}.`
          : `Faltam ${dinheiro(-a.media.diferenca)} para ${mes} alcançar ${base}.`,
    });
  }
  if (a.noMes.ajustesPct !== null && a.noMes.ajustesPct <= -5) {
    saida.push({
      codigo: 'ajustes',
      texto: `Ajustes e cancelamentos tiraram ${dinheiro(-a.noMes.ajustes)} de ${mes}, ${pct(a.noMes.ajustesPct)} do prêmio emitido.`,
    });
  }
  if (a.melhorMes) {
    saida.push({
      codigo: 'melhor_mes',
      texto: `O melhor mês de ${a.mes.slice(0, 4)} até agora é ${mesAno(a.melhorMes.mes)}, com ${dinheiro(a.melhorMes.valor)}.`,
    });
  }
  const forte = maior(a.semana, (s) => s.valor);
  const parte = forte && percentual(forte.valor, somar(a.semana, (s) => s.valor));
  if (forte && parte && parte >= 25 && parte <= 100 && a.noAno.apolices >= 30) {
    saida.push({
      codigo: 'semana',
      texto: `${forte.nome} é o dia mais forte de ${a.mes.slice(0, 4)}: ${pct(parte)} da produção.`,
    });
  }
  return saida.slice(0, 5);
}

/** Mês sem detalhe vem com as apólices zeradas na API: é falta de dado, não zero. */
export const apolicesDe = ({ situacao_mes, apolices }: MesCorretoraJustos) =>
  situacao_mes === 'sem_detalhe' && !apolices?.emitida_centavos && !apolices?.cancelada_centavos ? null : apolices ?? null;
