import { HeatmapLayer } from '@deck.gl/aggregation-layers';
import { ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import { rotular, type Grupo, type Localizada, type Rotulo } from './locais';
import { raio } from './modelo';

type Cor = [number, number, number, number];
export type Pino = Grupo<Localizada>;

/** De mais longe que isto os nomes não ajudam a achar a rua. */
const ZOOM_NOMES = 14;

/** Peso inteiro que soma perto de 255: o Safari do iPhone acumula o calor em 8 bits. */
export function peso(valor: number, total: number) {
  return total > 0 && valor > 0 ? Math.max(1, Math.round((255 * valor) / total)) : 0;
}

function rgba(hex: string | undefined, alfa: number): Cor {
  const n = Number.parseInt((hex ?? '#64748b').slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255, alfa];
}

function nomes(id: string, data: Rotulo[], escuro: boolean) {
  return new TextLayer<Rotulo>({
    id,
    data,
    getPosition: (r) => r.centro,
    getText: (r) => r.texto,
    getTextAnchor: (r) => r.ancora,
    getPixelOffset: (r) => r.desvio,
    getSize: 12,
    getColor: escuro ? [251, 252, 251, 255] : [26, 26, 25, 255],
    background: true,
    getBackgroundColor: escuro ? [35, 41, 51, 230] : [251, 252, 251, 230],
    backgroundPadding: [4, 2],
    // O padrão só tem letras sem acento.
    characterSet: 'auto',
    fontFamily: "'Hanken Grotesk', sans-serif",
    fontWeight: 600,
  });
}

const cortar = (nome: string) => (nome.length > 26 ? `${nome.slice(0, 25).trimEnd()}…` : nome);

export function camadasCalor(pontos: Localizada[]) {
  const total = pontos.reduce((s, c) => s + Math.max(0, c.realizado ?? 0), 0);
  return [
    new HeatmapLayer<Localizada>({
      id: 'calor',
      data: pontos.filter((c) => (c.realizado ?? 0) > 0),
      getPosition: (c) => [c.lng, c.lat],
      getWeight: (c) => peso(c.realizado ?? 0, total),
      radiusPixels: 46,
      opacity: 0.75,
    }),
  ];
}

export function camadasPinos({
  pinos,
  zoom,
  cores,
  selecionada,
  escuro,
  clicar,
}: {
  pinos: Pino[];
  zoom: number;
  cores: Map<string, string>;
  selecionada: string | null;
  escuro: boolean;
  clicar: (pino: Pino) => void;
}) {
  const maximo = Math.max(0, ...pinos.flatMap((p) => p.itens.map((c) => c.realizado ?? 0)));
  const ativo = (p: Pino) => p.itens.some((c) => c.id === selecionada);
  const tamanho = (p: Pino) =>
    (p.itens.length > 1 ? 13 : Math.max(7, raio(p.realizado, maximo))) + (ativo(p) ? 3 : 0);
  // O nome da escolhida tem a vez antes dos outros.
  const ordem = [...pinos].sort((a, b) => Number(ativo(b)) - Number(ativo(a)));
  return [
    new ScatterplotLayer<Pino>({
      id: 'pinos',
      data: pinos,
      getPosition: (p) => p.centro,
      radiusUnits: 'pixels',
      lineWidthUnits: 'pixels',
      stroked: true,
      getRadius: tamanho,
      getFillColor: (p) =>
        p.itens.length > 1 ? rgba('#182231', 245) : rgba(cores.get(p.itens[0]!.responsavel_id), 245),
      getLineColor: (p) => (ativo(p) ? [232, 182, 46, 255] : [255, 255, 255, 255]),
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
    nomes(
      'nomes',
      rotular(ordem, zoom, tamanho, (p) =>
        p.itens.length === 1 && (zoom >= ZOOM_NOMES || ativo(p)) ? cortar(p.itens[0]!.nome) : null,
      ),
      escuro,
    ),
  ];
}
