export interface ChartPalette {
  fg: string;
  fg2: string;
  fg3: string;
  surface: string;
  elevated: string;
  border: string;
  gridLine: string;
  gold: string;
  auto: string;
  residencial: string;
  demaisRe: string;
  base: string;
  good: string;
  bad: string;
  font: string;
}

const FALLBACK_PALETTE: ChartPalette = {
  fg: '#fbfcfb',
  fg2: '#cfd4dc',
  fg3: '#a6aeb9',
  surface: '#232933',
  elevated: '#2a313d',
  border: 'rgba(251, 252, 251, 0.18)',
  gridLine: 'rgba(251, 252, 251, 0.08)',
  gold: '#e8b734',
  auto: '#338ced',
  residencial: '#e76624',
  demaisRe: '#00a888',
  base: '#8d97a6',
  good: '#8ce0a6',
  bad: '#e5645b',
  font: 'Hanken Grotesk, system-ui, sans-serif',
};

let cachedTheme: string | null | undefined;
let cachedPalette: ChartPalette | null = null;

export function getChartPalette(): ChartPalette {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return FALLBACK_PALETTE;
  }
  const theme = document.documentElement.getAttribute('data-theme');
  if (cachedPalette && cachedTheme === theme) {
    return cachedPalette;
  }
  const styles = window.getComputedStyle(document.documentElement);
  const ler = (nome: string, fallback: string): string =>
    styles.getPropertyValue(nome).trim() || fallback;

  cachedTheme = theme;
  cachedPalette = {
    fg: ler('--text-primary', FALLBACK_PALETTE.fg),
    fg2: ler('--text-secondary', FALLBACK_PALETTE.fg2),
    fg3: ler('--text-muted', FALLBACK_PALETTE.fg3),
    surface: ler('--bg-surface', FALLBACK_PALETTE.surface),
    elevated: ler('--bg-elevated', FALLBACK_PALETTE.elevated),
    border: ler('--border-subtle', FALLBACK_PALETTE.border),
    gridLine: ler('--border-hairline', FALLBACK_PALETTE.gridLine),
    gold: ler('--schmid-dourado', FALLBACK_PALETTE.gold),
    auto: ler('--s-auto', FALLBACK_PALETTE.auto),
    residencial: ler('--s-res', FALLBACK_PALETTE.residencial),
    demaisRe: ler('--s-dre', FALLBACK_PALETTE.demaisRe),
    base: ler('--s-base', FALLBACK_PALETTE.base),
    good: ler('--success-text', FALLBACK_PALETTE.good),
    bad: ler('--error-text', FALLBACK_PALETTE.bad),
    font: ler('--fonte-principal', FALLBACK_PALETTE.font),
  };
  return cachedPalette;
}

export function buildAxisStyle(p: ChartPalette) {
  return {
    axisLine: { lineStyle: { color: p.border } },
    axisTick: { show: false },
    axisLabel: { color: p.fg3, fontFamily: p.font, fontSize: 11.5 },
    splitLine: { lineStyle: { color: p.gridLine } },
  };
}

export function buildTooltipStyle(p: ChartPalette, trigger: 'axis' | 'item' = 'axis') {
  return {
    trigger,
    confine: true,
    backgroundColor: p.elevated,
    borderColor: p.border,
    textStyle: { color: p.fg, fontFamily: p.font, fontSize: 12.5 },
    axisPointer: trigger === 'axis' ? { type: 'shadow' as const } : undefined,
  };
}
