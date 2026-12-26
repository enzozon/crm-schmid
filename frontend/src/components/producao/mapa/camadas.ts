import { HeatmapLayer } from '@deck.gl/aggregation-layers';
import { ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { RegioesProducao } from '../../../api/producao';
import { raio } from './modelo';

type Corretora = RegioesProducao['ranking'][number];
type Cor = [number, number, number, number];

export interface Pino {
  centro: [number, number];
  itens: Corretora[];
  realizado: number;
  aproximado: boolean;
}

/** Um pino por endereço: quem está no mesmo ponto vira um pino só, com a quantidade. */
export function agrupar(ranking: Corretora[]): Pino[] {
  const pinos = new Map<string, Pino>();
  for (const c of ranking) {
    if (c.lat === null || c.lng === null) continue;
    const chave = `${c.lat},${c.lng}`;
    const pino = pinos.get(chave) ?? {
      centro: [c.lng, c.lat],
      itens: [],
      realizado: 0,
      aproximado: false,
    };
    pino.itens.push(c);
    pino.realizado += Math.max(0, c.realizado ?? 0);
    pino.aproximado ||= (c.precisao ?? 5) >= 3;
    pinos.set(chave, pino);
  }
  return [...pinos.values()];
}

/** Peso inteiro que soma perto de 255: o Safari do iPhone acumula o calor em 8 bits. */
export function peso(valor: number, total: number) {
  return total > 0 && valor > 0 ? Math.max(1, Math.round((255 * valor) / total)) : 0;
}

function rgba(hex: string | undefined, alfa: number): Cor {
  const n = Number.parseInt((hex ?? '#64748b').slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255, alfa];
}

export function camadas(
  modo: 'calor' | 'pinos',
  pinos: Pino[],
  cores: Map<string, string>,
  selecionada: string | null,
  clicar: (pino: Pino) => void,
) {
  if (modo === 'calor') {
    const total = pinos.reduce((s, p) => s + p.realizado, 0);
    return [
      new HeatmapLayer<Pino>({
        id: 'calor',
        data: pinos.filter((p) => p.realizado > 0),
        getPosition: (p) => p.centro,
        getWeight: (p) => peso(p.realizado, total),
        radiusPixels: 46,
        opacity: 0.75,
      }),
    ];
  }
  const maximo = Math.max(0, ...pinos.map((p) => p.realizado));
  const ativo = (p: Pino) => p.itens.some((c) => c.id === selecionada);
  const cor = (p: Pino, alfa: number) =>
    rgba(p.itens.length > 1 ? '#182231' : cores.get(p.itens[0]!.responsavel_id), alfa);
  return [
    new ScatterplotLayer<Pino>({
      id: 'pinos',
      data: pinos,
      getPosition: (p) => p.centro,
      radiusUnits: 'pixels',
      lineWidthUnits: 'pixels',
      stroked: true,
      getRadius: (p) =>
        Math.max(p.itens.length > 1 ? 13 : 7, raio(p.realizado, maximo)) + (ativo(p) ? 4 : 0),
      // Aproximado: miolo claro e contorno na cor; exato: cheio com contorno branco.
      getFillColor: (p) => cor(p, p.aproximado && p.itens.length === 1 ? 70 : 235),
      getLineColor: (p) =>
        ativo(p) ? [232, 182, 46, 255] : p.aproximado ? cor(p, 255) : [255, 255, 255, 255],
      getLineWidth: (p) => (ativo(p) ? 4 : 2),
      pickable: true,
      onClick: ({ object }) => {
        if (object) clicar(object as Pino);
        return true;
      },
      updateTriggers: {
        getRadius: selecionada,
        getLineColor: selecionada,
        getLineWidth: selecionada,
      },
    }),
    new TextLayer<Pino>({
      id: 'quantidades',
      data: pinos.filter((p) => p.itens.length > 1),
      getPosition: (p) => p.centro,
      getText: (p) => String(p.itens.length),
      getSize: 13,
      getColor: [255, 255, 255, 255],
      fontFamily: 'sans-serif',
      fontWeight: 700,
    }),
  ];
}
