import { describe, expect, it } from 'vitest';
import type { RegioesProducao } from '../../../api/producao';
import { agrupar, peso } from './camadas';

const c = {
  id: 'a',
  realizado: 100,
  lat: -20,
  lng: -40,
  precisao: 1,
} as RegioesProducao['ranking'][number];

describe('camadas do mapa', () => {
  it('agrupa o mesmo endereço e ignora quem não tem localização', () => {
    const pinos = agrupar([
      c,
      { ...c, id: 'b', realizado: null, precisao: 2 },
      { ...c, id: 'd', lat: -19, precisao: 3 },
      { ...c, id: 'e', lat: null, lng: null, precisao: null },
    ]);
    expect(pinos.map((p) => [p.itens.length, p.realizado, p.aproximado])).toEqual([
      [2, 100, false],
      [1, 100, true],
    ]);
  });

  it('normaliza o peso do calor a partir de R$ em até 255', () => {
    expect([peso(500, 1000), peso(1, 1_000_000), peso(0, 10), peso(5, 0)]).toEqual([128, 1, 0, 0]);
  });
});
