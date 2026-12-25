import { useEffect, useState } from 'react';
import { getChartPalette } from '../chartTheme';

/** Paleta dos gráficos, relida quando o tema muda. */
export function usePaleta() {
  const [paleta, setPaleta] = useState(getChartPalette);
  useEffect(() => {
    const observer = new MutationObserver(() => setPaleta(getChartPalette()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  return paleta;
}
