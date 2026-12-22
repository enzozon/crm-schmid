import type { Map as MapaGL, StyleSpecification } from 'maplibre-gl';
import micro from '../../../assets/mapa/micro.geojson?url';
import intermediaria from '../../../assets/mapa/intermediaria.geojson?url';
import vizinhos from '../../../assets/mapa/vizinhos.geojson?url';
import { getChartPalette } from '../chartTheme';
import { proporcao, type Divisao, type Regiao } from './modelo';

// Pontos internos para rótulo e foco. O centro da caixa pode cair no oceano.
export const centros: Record<string, [number, number]> = {
  vitoria: [-40.68, -20.28],
  colatina: [-40.75, -19.04],
  'sao-mateus': [-39.99, -18.65],
  'cachoeiro-de-itapemirim': [-41.35, -20.77],
  'sudoeste-serrana': [-41.16, -20.15],
  noroeste: [-40.7, -18.55],
  caparao: [-41.6, -20.64],
  'litoral-sul': [-40.83, -20.87],
  'centro-oeste': [-40.73, -19.35],
  'central-sul': [-41.21, -20.9],
  'rio-doce': [-40.08, -19.46],
  nordeste: [-40.07, -18.52],
  metropolitana: [-40.43, -20.3],
  'central-serrana': [-40.71, -19.91],
};

const divisoes = ['micro', 'intermediaria'] as const;

export function estilo(): StyleSpecification {
  return {
    version: 8,
    sources: {
      vizinhos: { type: 'geojson', data: vizinhos },
      micro: { type: 'geojson', data: micro, promoteId: 'codigo' },
      intermediaria: { type: 'geojson', data: intermediaria, promoteId: 'codigo' },
    },
    layers: [
      { id: 'mar', type: 'background' },
      { id: 'terra', type: 'fill', source: 'vizinhos' },
      { id: 'limites', type: 'line', source: 'vizinhos' },
      ...divisoes.map(
        (source) =>
          ({
            id: source,
            type: 'fill-extrusion' as const,
            source,
            layout: { visibility: 'none' as const },
            paint: {
              // Reduzir a escala vertical em detalhe para a câmera não entrar no relevo.
              'fill-extrusion-height': [
                'interpolate',
                ['exponential', 0.5],
                ['zoom'],
                7,
                ['+', 1500, ['*', 30000, ['number', ['feature-state', 'valor'], 0]]],
                14,
                ['+', 12, ['*', 234, ['number', ['feature-state', 'valor'], 0]]],
              ],
            },
          }) satisfies StyleSpecification['layers'][number],
      ),
    ],
  };
}

export function aplicarTema(map: MapaGL, apresentando = false) {
  const p = apresentando
    ? { elevated: '#172b40', border: '#365470', gold: '#ffcd66', base: '#66778a', auto: '#338ced' }
    : getChartPalette();
  const claro = !apresentando && document.documentElement.dataset.theme === 'light';
  map.setPaintProperty('mar', 'background-color', claro ? '#dcebf2' : '#141e2b');
  map.setPaintProperty('terra', 'fill-color', p.elevated);
  map.setPaintProperty('limites', 'line-color', p.border);
  for (const id of divisoes) {
    map.setPaintProperty(id, 'fill-extrusion-color', [
      'case',
      ['boolean', ['feature-state', 'ativa'], false],
      p.gold,
      ['<=', ['number', ['feature-state', 'valor'], 0], 0],
      p.base,
      [
        'interpolate',
        ['linear'],
        ['number', ['feature-state', 'valor'], 0],
        0,
        '#b3e4f2',
        0.5,
        p.auto,
        1,
        '#153d91',
      ],
    ]);
  }
}

export function reduzirMovimento() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function atualizarAlturas(map: MapaGL, source: Divisao, regioes: Regiao[]) {
  for (const id of divisoes) {
    map.setLayoutProperty(id, 'visibility', id === source ? 'visible' : 'none');
  }
  const maximo = Math.max(0, ...regioes.map((r) => r.realizado));
  const alvos = regioes.map((r) => {
    const alvo = { source, id: r.codigo };
    const de = Number(map.getFeatureState(alvo)?.valor ?? 0);
    return { alvo, de, ate: proporcao(r.realizado, maximo) };
  });
  let frame = 0;
  const inicio = performance.now();
  function animar(agora: number) {
    const t = Math.max(0, Math.min(1, (agora - inicio) / 420));
    for (const { alvo, de, ate } of alvos) {
      map.setFeatureState(alvo, { valor: de + (ate - de) * t });
    }
    if (t < 1) frame = requestAnimationFrame(animar);
  }
  animar(reduzirMovimento() ? inicio + 420 : inicio);
  return () => cancelAnimationFrame(frame);
}
