import type { ChartPalette } from '../chartTheme';

/** Cancelada em barra e líquida em linha tracejada: distinguem-se pela forma, além da cor. */
export function seriesApolices(paleta: ChartPalette, cancelada: (number | null)[], liquida: (number | null)[]) {
  return [
    { name: 'Cancelada', type: 'bar', barMaxWidth: 18, itemStyle: { color: paleta.residencial }, data: cancelada },
    {
      name: 'Líquida', type: 'line', symbol: 'diamond', symbolSize: 9,
      itemStyle: { color: paleta.fg }, lineStyle: { color: paleta.fg, width: 2, type: 'dashed' }, data: liquida,
    },
  ];
}
