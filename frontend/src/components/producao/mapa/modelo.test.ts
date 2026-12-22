import { expect, it } from 'vitest';
import { divisaoPorZoom, pontos, proporcao, raio } from './modelo';

it('mantém a divisão entre os limiares relativos ao enquadramento', () => {
  expect(divisaoPorZoom(0, 'micro')).toBe('intermediaria');
  expect(divisaoPorZoom(0.6, 'micro')).toBe('micro');
  expect(divisaoPorZoom(0.6, 'intermediaria')).toBe('intermediaria');
  expect(divisaoPorZoom(1, 'intermediaria')).toBe('micro');
});

it('usa proporção linear e raiz para o raio com mínimo para valores não positivos', () => {
  expect(proporcao(25, 100)).toBe(0.25);
  expect(proporcao(-2, 100)).toBe(0);
  expect(proporcao(0, 0)).toBe(0);
  expect(raio(25, 100)).toBe(raio(100, 100) / 2);
  expect(raio(-1, 0)).toBeGreaterThan(0);
});

it('agrupa pelo município mesmo em coordenadas próximas, destaca busca e ignora sem localização', () => {
  const a = { lat: -20, lng: -40, codigo_ibge: 1, nome: 'Ágata' };
  const lista = [
    a,
    { ...a, nome: 'Beta' },
    { ...a, codigo_ibge: 2, nome: 'Delta' },
    { ...a, lat: null },
  ];
  const grupos = pontos(lista, false, 'agata');
  expect(grupos.map((p) => p.itens.length)).toEqual([2, 1]);
  expect(grupos.map((p) => p.destaque)).toEqual([true, false]);
  expect(pontos(lista, true, 'agata').map((p) => p.destaque)).toEqual([true, false, false]);
});
