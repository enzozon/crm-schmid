import { describe, expect, it } from 'vitest';
import type { RegioesProducao } from '../../../api/producao';
import {
  agrupar,
  conta,
  doTrecho,
  exata,
  pico,
  pixel,
  porBairro,
  rotular,
  semEndereco,
  temPino,
  tocado,
  separar,
  zoomDeRua,
  type Corretora,
  type Localizada,
} from './locais';

const base = {
  id: 'a',
  nome: 'Alfa Fictícia',
  municipio: 'Vitória',
  grupo: 'regiao',
  realizado: 100,
  lat: -20.3,
  lng: -40.3,
  precisao: 1,
} as Localizada;
const um = (id: string, mudancas: Partial<Corretora> = {}) =>
  ({ ...base, id, ...mudancas }) as Localizada;

describe('pinos do mapa', () => {
  it('só rua com número vira pino: rua, bairro, cidade e fora do ES ficam de fora', () => {
    const lista = [1, 2, 3, 4, 5, null].map((precisao, i) => um(`p${i}`, { precisao }));
    lista.push(um('fora', { grupo: 'fora_es' }), um('sem', { lat: null, lng: null } as never));
    expect(lista.filter(exata).map((c) => c.precisao)).toEqual([1, 2]);
  });

  it('na mesma rua, só as do trecho ganham pino, e não contam como exatas', () => {
    const lista = [um('rua', { precisao: 3 }), um('trecho', { precisao: 3, trecho: true })];
    expect(lista.filter(temPino).map((c) => c.id)).toEqual(['trecho']);
    expect(lista.filter(doTrecho).map((c) => c.id)).toEqual(['trecho']);
    expect(lista.filter(exata)).toEqual([]);
  });

  it('cheios e vazados se agrupam juntos', () => {
    const lista = [um('a'), um('b', { precisao: 3, trecho: true })];
    expect(agrupar(lista, 18).map((g) => g.itens.length)).toEqual([2]);
  });

  it('junta o que se encosta, separa ao aproximar e marca o endereço da maior', () => {
    const lista = [um('a'), um('b', { lng: -40.301, realizado: 900 }), um('c', { realizado: null })];
    const longe = agrupar(lista, 8);
    expect(longe.map((g) => [g.itens.length, g.realizado, g.centro])).toEqual([
      [3, 1000, [-40.301, -20.3]],
    ]);
    expect(agrupar(lista, 18).map((g) => g.itens.length)).toEqual([1, 2]);
  });

  it('nenhum pino fica encostado em outro, em qualquer zoom', () => {
    const lista = Array.from({ length: 200 }, (_, i) =>
      um(`p${i}`, { lat: -20.3 + ((i * 37) % 100) / 900, lng: -40.3 + ((i * 61) % 100) / 900 }),
    );
    for (const zoom of [7, 11, 14, 17]) {
      const grupos = agrupar(lista, zoom);
      expect(grupos.reduce((s, g) => s + g.itens.length, 0)).toBe(200);
      const em = grupos.map((g) => pixel(...g.centro, zoom));
      em.forEach((a, i) =>
        em.slice(i + 1).forEach((b) => {
          expect(Math.hypot(a[0] - b[0], a[1] - b[1])).toBeGreaterThanOrEqual(36);
        }),
      );
    }
  });

  it('o clique no grupo leva a um zoom em que ele se abre; o mesmo prédio não tem zoom', () => {
    const lista = [um('a'), um('b', { lng: -40.301 })];
    const destino = separar(lista, 8, 700, 560)!;
    expect(agrupar(lista, destino.zoom)).toHaveLength(2);
    expect(destino.lng).toBeCloseTo(-40.3005);
    expect(separar([um('a'), um('b')], 8, 700, 560)).toBeNull();
  });

  it('o zoom de rua deixa a corretora sozinha ou só com o prédio dela', () => {
    const lista = [um('a'), um('b'), um('c', { lng: -40.30008 })];
    const zoom = zoomDeRua('a', lista, 7);
    const grupo = agrupar(lista, zoom).find((g) => g.itens.some((c) => c.id === 'a'))!;
    expect(zoom).toBeGreaterThan(17);
    expect(grupo.itens.map((c) => c.id)).toEqual(['a', 'b']);
    expect(zoomDeRua('a', [um('a')], 7)).toBe(17);
    expect(zoomDeRua('a', [um('a')], 19)).toBe(19);
  });

  it('nome não cobre pino nem outro nome: sem lugar, não aparece', () => {
    const lado = 0.0004;
    const lista = Array.from({ length: 49 }, (_, i) =>
      um(`p${i}`, { lat: -20.3 + (i % 7) * lado, lng: -40.3 + Math.floor(i / 7) * lado }),
    );
    const grupos = agrupar(lista, 17);
    const rotulos = rotular(grupos, 17, () => 10, () => 'Corretora Fictícia');
    expect(rotulos.length).toBeGreaterThan(0);
    expect(rotulos.length).toBeLessThan(grupos.length);
    expect(rotular(grupos.slice(0, 1), 17, () => 10, () => 'Alfa')[0]).toMatchObject({
      ancora: 'start',
      desvio: [15, 0],
    });
    // Na borda direita da tela o nome passa para a esquerda do pino.
    const tela = { centro: [-40.3016, -20.3] as [number, number], largura: 320, altura: 340 };
    expect(rotular(grupos.slice(0, 1), 17, () => 10, () => 'Alfa', tela)[0]?.ancora).toBe('end');
    // Rente ao pé da tela, o nome não cobre os créditos do Google.
    const pe = { ...tela, centro: [-40.3, -20.3] as [number, number], altura: 60 };
    expect(rotular(grupos.slice(0, 1), 17, () => 10, () => 'Alfa\nBeta', pe)).toEqual([]);
  });
});

describe('sem endereço exato', () => {
  const ranking = [
    um('a', { realizado: 1000 }),
    um('b', { realizado: 500, precisao: 4, falta: 'cpf' }),
    um('c', { realizado: 70, precisao: 5, municipio: 'Serra', falta: 'rua' }),
    um('d', { realizado: 30, grupo: 'sem_localizacao', municipio: null, precisao: null }),
    um('e', { realizado: null, precisao: 3, falta: 'numero' }),
    um('f', { realizado: 300, grupo: 'fora_es', municipio: 'São Paulo', precisao: null }),
  ];

  it('lista por cidade todas as do ES que não têm pino', () => {
    const { total, cidades } = semEndereco(ranking);
    expect(total).toBe(4);
    expect(cidades.map((c) => [c.cidade, c.itens.map((i) => i.id), c.realizado])).toEqual([
      ['Vitória', ['b', 'e'], 500],
      ['Serra', ['c'], 70],
      ['Sem cidade', ['d'], 30],
    ]);
  });

  it('pinos, lista, fora do ES e o que não tem corretora somam a Visão Geral', () => {
    const linhas = conta({
      ranking,
      escopo: 'grupo',
      kpis: { total: { valor: 1949.45, fonte: 'mapa_pdf' } },
      faixas: { sem_localizacao: { nao_vinculado: 50 }, diferenca_nao_discriminada: -0.55 },
    } as RegioesProducao);
    expect(linhas.map(([, valor]) => valor)).toEqual([1000, 600, 300, 50, -0.55, 1949.45]);
    const parcelas = linhas.slice(0, -1).reduce((s, [, valor]) => s + valor!, 0);
    expect(parcelas).toBeCloseTo(linhas.at(-1)![1]!, 2);
  });
});

describe('contas com o trecho da rua', () => {
  it('cada corretora entra em uma parcela só, e a do trecho sai da lista', () => {
    const ranking = [
      um('a', { realizado: 1000 }),
      um('t', { realizado: 200, precisao: 3, trecho: true, falta: 'rua_nao_achada' }),
      um('r', { realizado: 70, precisao: 3, falta: 'rua_nao_achada' }),
    ];
    expect(semEndereco(ranking).cidades.flatMap((c) => c.itens.map((i) => i.id))).toEqual(['r']);
    const linhas = conta({
      ranking,
      escopo: 'carteira',
      kpis: { total: { valor: 1270, fonte: 'mapa_pdf' } },
      faixas: { sem_localizacao: { nao_vinculado: 0 }, diferenca_nao_discriminada: null },
    } as RegioesProducao);
    expect(linhas).toEqual([
      ['Nos pinos', 1000],
      ['Nos pinos com número aproximado', 200],
      ['Sem endereço exato', 70],
      ['Fora do ES', 0],
      ['Total da Visão Geral', 1270],
    ]);
  });
});

describe('calor por bairro', () => {
  const ranking = [
    um('a', { realizado: 100, bairro: 'Praia do Canto' }),
    um('b', { realizado: 900, precisao: 4, bairro: 'PRAIA DO CANTO ', lat: -20.302 }),
    um('c', { realizado: 400, precisao: 3, bairro: 'Centro' }),
    um('d', { realizado: 50, bairro: 'Centro', municipio: 'Serra' }),
    um('e', { realizado: 7000, precisao: 5, bairro: 'Centro' }),
    um('f', { realizado: 10, bairro: null }),
  ];

  it('soma por bairro e cidade, da maior para a menor, sem o centro do município', () => {
    const { areas, pontos, semBairro } = porBairro(ranking);
    expect(areas.map((a) => [a.bairro, a.municipio, a.realizado, a.itens.map((c) => c.id)])).toEqual(
      [
        ['Praia do Canto', 'Vitória', 1000, ['b', 'a']],
        ['Centro', 'Vitória', 400, ['c']],
        ['Centro', 'Serra', 50, ['d']],
      ],
    );
    expect(areas.map((a) => a.rotulo)).toEqual([
      'Praia do Canto',
      'Centro, Vitória',
      'Centro, Serra',
    ]);
    expect(areas[0]!.lat).toBeCloseTo(-20.301);
    expect(pontos.map((c) => c.id)).not.toContain('e');
    expect(semBairro).toEqual({ n: 1, realizado: 10 });
  });

  it('o toque pega a área mais perto e ignora o vazio', () => {
    const { areas } = porBairro([um('a', { bairro: 'A' }), um('b', { bairro: 'B', lng: -40.2 })]);
    const grupos = agrupar(areas, 12);
    expect(tocado(grupos, -40.201, -20.3, 12, () => 0)?.itens[0]!.bairro).toBe('B');
    expect(tocado(grupos, -40.25, -20.3, 12, () => 0)).toBeUndefined();
  });

  it('a legenda da mancha soma o que está junto e muda com o zoom', () => {
    const pontos = [um('a', { realizado: 100 }), um('b', { realizado: 300, lng: -40.29 })];
    expect(pico(pontos, [-40.3, -20.3], 5)).toBeCloseTo(400, 0);
    expect(pico(pontos, [-40.3, -20.3], 15)).toBeCloseTo(300);
    expect(pico([], [-40.3, -20.3], 8)).toBe(0);
  });

  it('a legenda da mancha não dá R$ quando o peso arredondado não representa o valor', () => {
    const pontos = [
      um('a', { realizado: 1_000_000, lng: -30 }),
      um('b', { realizado: 100 }),
      um('c', { realizado: 1_000, lng: -40.29 }),
    ];
    expect(pico(pontos, [-40.3, -20.3], 15)).toBeNull();
    expect(pico(pontos, [-30, -20.3], 15)).toBeCloseTo(1_000_000);
  });
});
