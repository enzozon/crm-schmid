import { lerCssVar } from '../../utils/producaoFormat';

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

export function getChartPalette(): ChartPalette {
  return {
    fg: lerCssVar('--text-primary', '#fbfcfb'),
    fg2: lerCssVar('--text-secondary', '#cfd4dc'),
    fg3: lerCssVar('--text-muted', '#a6aeb9'),
    surface: lerCssVar('--bg-surface', '#232933'),
    elevated: lerCssVar('--bg-elevated', '#2a313d'),
    border: lerCssVar('--border-subtle', 'rgba(251, 252, 251, 0.18)'),
    gridLine: lerCssVar('--border-hairline', 'rgba(251, 252, 251, 0.08)'),
    gold: lerCssVar('--schmid-dourado', '#e8b734'),
    auto: lerCssVar('--s-auto', '#338ced'),
    residencial: lerCssVar('--s-res', '#e76624'),
    demaisRe: lerCssVar('--s-dre', '#00a888'),
    base: lerCssVar('--s-base', '#8d97a6'),
    good: lerCssVar('--success-text', '#8ce0a6'),
    bad: lerCssVar('--error-text', '#e5645b'),
    font: lerCssVar('--fonte-principal', 'Hanken Grotesk, system-ui, sans-serif'),
  };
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
