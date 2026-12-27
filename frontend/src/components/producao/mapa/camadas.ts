import { HeatmapLayer } from '@deck.gl/aggregation-layers';
import { ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import { formatarCurto } from '../../../utils/producaoFormat';
import {
  doTrecho,
  peso,
  RAIO_CALOR,
  rotular,
  somaPositiva,
  type Area,
  type Grupo,
  type Localizada,
  type Rotulo,
  type Tela,
} from './locais';
import { proporcao, raio } from './modelo';

type Cor = [number, number, number, number];
export type Pino = Grupo<Localizada>;

/** De mais longe que isto os nomes não ajudam a achar a rua. */
const ZOOM_NOMES = 14;
/** A mesma de .google-area em google.css. */
const COR_AREA = '#e76624';

function rgba(hex: string | undefined, alfa: number): Cor {
  const n = Number.parseInt((hex ?? '#64748b').slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255, alfa];
}

const FONTE = "'Hanken Grotesk', sans-serif";
let lapis: CanvasRenderingContext2D | null | undefined;

function medir(linha: string) {
  lapis ??= document.createElement('canvas').getContext('2d');
  if (!lapis?.measureText) return linha.length * 8;
  lapis.font = `600 12px ${FONTE}`;
  return lapis.measureText(linha).width;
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
    fontFamily: FONTE,
    fontWeight: 600,
  });
}

const cortar = (nome: string) => (nome.length > 26 ? `${nome.slice(0, 25).trimEnd()}…` : nome);

/** Distância em que dois bairros viram um: na mancha, os pontos; nas áreas, os maiores círculos. */
export const ENCOSTA_AREA = { mancha: 36, bairros: 64 };

/** O mesmo raio no mapa e na legenda. */
export function raioArea(valor: number, maximo: number) {
  return 11 + 20 * Math.sqrt(proporcao(valor, maximo));
}

export function nomeArea({ itens }: Grupo<Area>) {
  const outros = itens.length - 1;
  return outros
    ? `${cortar(itens[0]!.rotulo)}\n+ ${outros} ${outros === 1 ? 'bairro' : 'bairros'}`
    : cortar(itens[0]!.rotulo);
}

export function camadasCalor({
  versao,
  pontos,
  areas,
  zoom,
  tela,
  aberta,
  escuro,
}: {
  versao: 'mancha' | 'bairros';
  pontos: Localizada[];
  areas: Grupo<Area>[];
  zoom: number;
  tela: Tela;
  aberta: string | null;
  escuro: boolean;
}) {
  const maximo = Math.max(0, ...areas.map((g) => g.realizado));
  const ativa = (g: Grupo<Area>) => g.itens.some((a) => a.chave === aberta);
  const tamanho = (g: Grupo<Area>) => (versao === 'mancha' ? 4 : raioArea(g.realizado, maximo));
  const total = somaPositiva(pontos);
  return [
    versao === 'mancha' &&
      new HeatmapLayer<Localizada>({
        id: 'calor',
        data: pontos.filter((c) => (c.realizado ?? 0) > 0),
        getPosition: (c) => [c.lng, c.lat],
        getWeight: (c) => peso(c.realizado ?? 0, total),
        radiusPixels: RAIO_CALOR,
        opacity: 0.75,
      }),
    new ScatterplotLayer<Grupo<Area>>({
      id: 'areas',
      data: areas,
      getPosition: (g) => g.centro,
      radiusUnits: 'pixels',
      lineWidthUnits: 'pixels',
      stroked: true,
      getRadius: tamanho,
      getFillColor: versao === 'mancha' ? [24, 34, 49, 255] : rgba(COR_AREA, 150),
      getLineColor: (g) =>
        ativa(g)
          ? escuro
            ? [251, 252, 251, 255]
            : [26, 26, 25, 255]
          : versao === 'mancha'
            ? [255, 255, 255, 255]
            : rgba(COR_AREA, 255),
      getLineWidth: (g) => (ativa(g) ? 3 : 1.5),
      updateTriggers: {
        getRadius: [versao, maximo],
        getFillColor: versao,
        getLineColor: [aberta, versao, escuro],
        getLineWidth: aberta,
      },
    }),
    nomes(
      'nomes-areas',
      rotular(
        [...areas].sort((a, b) => Number(ativa(b)) - Number(ativa(a))),
        zoom,
        // Na mancha o nome fica para fora da parte mais quente.
        (g) => (versao === 'mancha' ? 20 : tamanho(g)),
        (g) => `${nomeArea(g)}\n${formatarCurto(g.realizado)}`,
        tela,
        medir,
      ),
      escuro,
    ),
  ];
}

export function camadasPinos({
  pinos,
  zoom,
  tela,
  cores,
  selecionada,
  escuro,
  clicar,
}: {
  pinos: Pino[];
  zoom: number;
  tela: Tela;
  cores: Map<string, string>;
  selecionada: string | null;
  escuro: boolean;
  clicar: (pino: Pino) => void;
}) {
  const maximo = Math.max(0, ...pinos.flatMap((p) => p.itens.map((c) => c.realizado ?? 0)));
  const ativo = (p: Pino) => p.itens.some((c) => c.id === selecionada);
  // Vazado: só o contorno, na cor do responsável. O grupo continua cheio, com o número.
  const vazado = (p: Pino) => p.itens.length === 1 && doTrecho(p.itens[0]!);
  const cor = (p: Pino, alfa: number) => rgba(cores.get(p.itens[0]!.responsavel_id), alfa);
  const tamanho = (p: Pino) =>
    (p.itens.length > 1 ? 13 : Math.max(vazado(p) ? 9 : 7, raio(p.realizado, maximo))) +
    (ativo(p) ? 3 : 0);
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
      getFillColor: (p) => {
        if (p.itens.length > 1) return rgba('#182231', 245);
        // Véu quase transparente: o mapa aparece e o miolo continua clicável.
        if (vazado(p)) return escuro ? [35, 41, 51, 90] : [251, 252, 251, 90];
        return cor(p, 245);
      },
      getLineColor: (p) =>
        ativo(p) ? [232, 182, 46, 255] : vazado(p) ? cor(p, 255) : [255, 255, 255, 255],
      getLineWidth: (p) => (ativo(p) ? 4 : vazado(p) ? 3 : 2),
      pickable: true,
      onClick: ({ object }) => {
        if (object) clicar(object as Pino);
        return true;
      },
      updateTriggers: {
        getRadius: selecionada,
        getFillColor: escuro,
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
      rotular(
        ordem,
        zoom,
        tamanho,
        (p) =>
          p.itens.length === 1 && (zoom >= ZOOM_NOMES || ativo(p))
            ? cortar(p.itens[0]!.nome)
            : null,
        tela,
        medir,
      ),
      escuro,
    ),
  ];
}
