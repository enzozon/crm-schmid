import { expect, it } from 'vitest';
import csv from '../../../../../docs/specs/041-municipios-es.csv?raw';

const arquivos = import.meta.glob<string>('../../../assets/mapa/*.geojson', {
  query: '?raw', import: 'default', eager: true,
});

it('mantém as três malhas abaixo de 500 KB', () => {
  expect(Object.keys(arquivos)).toHaveLength(3);
  expect(new TextEncoder().encode(Object.values(arquivos).join('')).length).toBeLessThan(500000);
});

it.each([['micro', 2, 10], ['intermediaria', 3, 4]] as const)(
  'cobre os 78 municípios com os slugs da API em %s',
  (divisao, coluna, total) => {
    const esperado = new Map<string, number>();
    for (const linha of csv.trim().split('\n').slice(1)) {
      const nome = linha.split(',')[coluna]!;
      esperado.set(nome, (esperado.get(nome) ?? 0) + 1);
    }
    const { features } = JSON.parse(arquivos[`../../../assets/mapa/${divisao}.geojson`]!);
    expect(features).toHaveLength(total);
    let soma = 0;
    for (const { properties: { codigo, nome, municipios }, geometry } of features) {
      expect(codigo).toBe(nome.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replaceAll(' ', '-'));
      expect(municipios).toBe(esperado.get(nome));
      esperado.delete(nome);
      soma += municipios;
      const pontos = geometry.coordinates.flat(geometry.type === 'Polygon' ? 1 : 2);
      expect(pontos.every(([lng]: number[]) => lng! < -39)).toBe(true);
    }
    expect(soma).toBe(78);
    expect(esperado.size).toBe(0);
  },
);
