import { describe, expect, it } from 'vitest';
import {
  analisar, diasUteisAte, fimDoMes, gerarInsights, mesAno, montarSerie,
  type Consulta, type Dia, type Mes, type Serie,
} from './contas';
import { listaMeses } from './textos';

const dia = (date: string, premium_cents: number, adjustment_cents = 0, documents = 1): Dia =>
  ({ date, premium_cents, adjustment_cents, documents });

/** Totais mensais sempre iguais à soma dos dias, como a API garante. */
function serie(corte: string, dias: Dia[], inicio = '2026-01-01', comissao: number | null = 100): Serie {
  const meses: Mes[] = [];
  for (let m = `${inicio.slice(0, 7)}-01`; m <= corte;) {
    const doMes = dias.filter((d) => d.date.slice(0, 7) === m.slice(0, 7));
    const soma = (k: 'premium_cents' | 'adjustment_cents' | 'documents') => doMes.reduce((s, d) => s + d[k], 0);
    meses.push({ month: m, premium_cents: soma('premium_cents'), adjustment_cents: soma('adjustment_cents'), documents: soma('documents'),
      movement_cents: 0, movement_rows: 0, commission_csv_cents: null, commission_panel_cents: comissao, commission_provisional: false });
    const f = new Date(`${fimDoMes(m)}T00:00:00Z`);
    f.setUTCDate(f.getUTCDate() + 1);
    m = f.toISOString().slice(0, 10);
  }
  return { corte, inicio, dias, meses };
}
const codigos = (s: Serie) => gerarInsights(analisar(s)).map((i) => i.codigo);

describe('lista de meses', () => {
  it('junta três ou mais seguidos em intervalo', () => {
    expect(listaMeses(['2026-06-01', '2026-01-01', '2026-02-01', '2026-04-01', '2026-05-01'])).toBe('jan/2026, fev/2026, abr/2026 a jun/2026');
    expect(listaMeses([])).toBe('');
  });
});

describe('datas da Justos', () => {
  it('conta segunda a sexta e acha o fim do mês, inclusive em fevereiro e na virada do ano', () => {
    expect(diasUteisAte('2026-12-22')).toBe(16);
    expect(diasUteisAte('2026-12-31')).toBe(23);
    expect(diasUteisAte('2026-08-02')).toBe(0);
    expect(fimDoMes('2026-02-01')).toBe('2026-02-28');
    expect(fimDoMes('2026-12-01')).toBe('2026-12-31');
    expect(mesAno('2026-12-01')).toBe('dez/2026');
  });
});

describe('comparação até o mesmo dia', () => {
  it('ignora o que o mês anterior produziu depois do dia do corte', () => {
    const a = analisar(serie('2026-12-22', [
      dia('2026-11-10', 10000), dia('2026-11-22', 10000), dia('2026-11-23', 99999), dia('2026-12-22', 22400),
    ]));
    expect(a.comparacao).toEqual({ mes: '2026-11-01', ateDia: 22, anterior: 20000, pct: 12 });
    expect(gerarInsights(a)[0]?.texto).toMatch(/^Até o dia 22, dez\/2026 está 12% acima de nov\/2026/);
  });
  it('com mês anterior mais curto, compara até o último dia dele', () => {
    const a = analisar(serie('2026-03-31', [dia('2026-02-28', 5000), dia('2026-03-31', 2500)]));
    expect(a.comparacao).toMatchObject({ mes: '2026-02-01', ateDia: 28, anterior: 5000, pct: -50 });
    expect(a.acumulado?.anterior).toHaveLength(28);
    expect(a.acumulado?.atual).toHaveLength(31);
  });
  it('base zero compara valores, mas não gera percentual nem frase', () => {
    const s = serie('2026-12-22', [dia('2026-12-10', 5000)]);
    expect(analisar(s).comparacao).toMatchObject({ anterior: 0, pct: null });
    expect(codigos(s)).not.toContain('comparacao');
  });
  it('primeiro mês da série e mês anterior lido pela metade ficam sem comparação', () => {
    expect(analisar(serie('2026-01-30', [dia('2026-01-10', 5000)])).comparacao).toBeNull();
    expect(analisar(serie('2026-12-22', [dia('2026-11-20', 5000)], '2026-11-15')).comparacao).toBeNull();
  });
});

describe('projeção', () => {
  it('acumulado ÷ dias úteis passados × dias úteis do mês, em centavos inteiros', () => {
    const a = analisar(serie('2026-12-22', [dia('2026-12-10', 100001)]));
    expect(a.projecao).toBe(Math.round((100001 * 23) / 16));
    expect(Number.isInteger(a.projecao)).toBe(true);
  });
  it('com menos de 3 dias úteis é cedo: sem projeção nem comparação', () => {
    const s = serie('2026-12-02', [dia('2026-11-02', 5000), dia('2026-12-01', 5000)]);
    expect(analisar(s)).toMatchObject({ cedo: true, projecao: null, comparacao: null });
    expect(codigos(s)).toEqual(['melhor_mes']);
    expect(analisar(serie('2026-12-03', s.dias))).toMatchObject({ cedo: false });
  });
  it('mês completo ou com produção negativa não projeta', () => {
    expect(analisar(serie('2026-11-30', [dia('2026-11-10', 5000)])).projecao).toBeNull();
    expect(analisar(serie('2026-12-22', [dia('2026-12-10', 5000, -9000)])).projecao).toBeNull();
  });
});

describe('totais, ajustes e destaques', () => {
  it('desconta o ajuste negativo da produção e mede o peso dele sobre o prêmio', () => {
    const s = serie('2026-12-22', [dia('2026-12-10', 10000, 0, 3), dia('2026-12-11', 0, -2500, 0)]);
    const a = analisar(s);
    expect(a.noMes).toMatchObject({ producao: 7500, premio: 10000, ajustes: -2500, ajustesPct: -25, apolices: 3, premioMedio: 3333, comissaoPct: 1 });
    expect(a.acumulado?.atual.slice(9, 11)).toEqual([10000, 7500]);
    // o dia passa de 100% do mês: a frase do dia único não sai
    expect(codigos(s)).toEqual(['projecao', 'ajustes', 'melhor_mes']);
  });
  it('sem apólice ou sem comissão informada, não inventa média nem percentual', () => {
    const a = analisar(serie('2026-12-22', [], '2026-12-01', null));
    expect(a.noMes).toMatchObject({ premioMedio: null, ajustesPct: null, comissao: null, comissaoPct: null });
    expect(gerarInsights(a)).toEqual([]);
  });
  it('média só com os 3 meses anteriores completos', () => {
    const dias = [dia('2026-09-10', 3000), dia('2026-10-10', 6000), dia('2026-11-10', 9000), dia('2026-12-10', 4000)];
    expect(analisar(serie('2026-12-22', dias)).media).toMatchObject({ valor: 6000, de: '2026-09-01', ate: '2026-11-01', diferenca: -2000 });
    expect(analisar(serie('2026-12-22', dias, '2026-10-01')).media).toBeNull();
    expect(analisar(serie('2026-12-22', dias, '2026-09-05')).media).toBeNull();
  });
  it('acha melhor dia, melhor mês e soma por dia da semana do ano', () => {
    const a = analisar(serie('2026-12-22', [dia('2026-11-09', 9000), dia('2026-12-07', 2000), dia('2026-12-12', 500)]));
    expect(a.melhorDia).toEqual({ data: '2026-11-09', valor: 9000 });
    expect(a.melhorMes).toEqual({ mes: '2026-11-01', valor: 9000 });
    expect(a.semana.map((s) => [s.nome, s.valor])).toEqual([
      ['Segunda', 11000], ['Terça', 0], ['Quarta', 0], ['Quinta', 0], ['Sexta', 0], ['Sábado', 500],
    ]);
  });
  it('nunca passa de 5 frases', () => {
    const s = serie('2026-12-22', [
      dia('2026-09-10', 90000), dia('2026-10-10', 90000), dia('2026-11-10', 90000),
      dia('2026-12-10', 50000, 0, 40), dia('2026-12-11', 40000, -10000),
    ]);
    expect(codigos(s)).toEqual(['comparacao', 'projecao', 'dia_unico', 'media', 'ajustes']);
  });
});

describe('montar a série', () => {
  const s = serie('2026-12-22', [dia('2026-12-10', 5000)], '2026-12-01');
  const oficial = (mes: Mes, corte: string): Consulta['oficial'][number] =>
    ({ importacao_id: 'x', publicado_em: '2026-12-01T12:00:00Z', corte, aberta: false, mes });
  const nov = { ...s.meses[0]!, month: '2026-11-01', premium_cents: 700 };
  const vigente = { pacote: { start: s.inicio, end: s.corte, days: s.dias, months: s.meses } } as unknown as Consulta['vigente'];

  it('usa a coleta e completa com o mês publicado que ela não traz, sem repetir', () => {
    const r = montarSerie({ comissao_visivel: true, vigente, oficial: [oficial(nov, '2026-11-30'), oficial({ ...s.meses[0]!, premium_cents: 1 }, '2026-12-20')] });
    expect(r?.meses.map((m) => m.premium_cents)).toEqual([700, 5000]);
    expect(r?.corte).toBe('2026-12-22');
  });
  it('só com publicados, usa o corte do último e fica sem contas por dia', () => {
    const r = montarSerie({ comissao_visivel: true, vigente: null, oficial: [oficial(nov, '2026-11-28')] });
    expect(r).toMatchObject({ corte: '2026-11-28', inicio: null, dias: [] });
    expect(analisar(r!)).toMatchObject({ comparacao: null, acumulado: null, semana: [], noMes: { premio: 700 } });
  });
  it('sem nada, não há série', () => {
    expect(montarSerie({ comissao_visivel: true, vigente: null, oficial: [] })).toBeNull();
  });
});
