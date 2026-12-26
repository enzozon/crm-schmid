import { describe, expect, it } from 'vitest';
import { peso } from './camadas';

describe('camadas do mapa', () => {
  it('normaliza o peso do calor a partir de R$ em até 255', () => {
    expect([peso(500, 1000), peso(1, 1_000_000), peso(0, 10), peso(5, 0)]).toEqual([128, 1, 0, 0]);
  });
});
