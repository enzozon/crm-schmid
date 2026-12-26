import { describe, expect, it } from 'vitest';
import type { RegioesProducao } from '../../../api/producao';
import {
  agrupar,
  conta,
  exata,
  pixel,
  rotular,
  semEndereco,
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
