import { describe, expect, it } from 'vitest';
import { camadasPinos } from './camadas';
import { agrupar, peso, type Localizada } from './locais';

describe('camadas do mapa', () => {
  it('normaliza o peso do calor a partir de R$ em até 255', () => {
    expect([peso(500, 1000), peso(1, 1_000_000), peso(0, 10), peso(5, 0)]).toEqual([128, 1, 0, 0]);
  });

  it('pino do trecho é só contorno na cor do responsável; o grupo segue cheio', () => {
    const um = (id: string, lat: number, trecho: boolean) =>
      ({ id, lat, lng: -40.3, trecho, precisao: trecho ? 3 : 1, grupo: 'regiao',
         realizado: 10, responsavel_id: 'r1', nome: id }) as Localizada;
    const pinos = agrupar(
      [um('cheio', -20, false), um('vazado', -21, true), um('g1', -22, true), um('g2', -22, false)],
      12,
    );
    const [camada] = camadasPinos({
      pinos,
      zoom: 12,
      tela: { centro: [-40.3, -20], largura: 700, altura: 560 },
      cores: new Map([['r1', '#338ced']]),
      selecionada: null,
      escuro: false,
      clicar: () => {},
    });
    const props = camada!.props as unknown as Record<
      'getFillColor' | 'getLineColor',
      (p: (typeof pinos)[number]) => number[]
    >;
    const de = (id: string) => pinos.find((p) => p.itens.some((c) => c.id === id))!;
    const azul = [0x33, 0x8c, 0xed];
    expect(props.getFillColor(de('cheio'))).toEqual([...azul, 245]);
    expect(props.getFillColor(de('vazado'))[3]).toBeLessThan(100);
    expect(props.getLineColor(de('vazado'))).toEqual([...azul, 255]);
    expect(props.getFillColor(de('g1'))[3]).toBe(245);
  });
});
