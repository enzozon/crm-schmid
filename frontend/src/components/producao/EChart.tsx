import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, HeatmapChart, LineChart, TreemapChart } from 'echarts/charts';
import {
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { LegacyGridContainLabel } from 'echarts/features';
import { SVGRenderer } from 'echarts/renderers';
import type { ECElementEvent, EChartsCoreOption } from 'echarts/core';

echarts.use([
  BarChart,
  LineChart,
  HeatmapChart,
  TreemapChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  VisualMapComponent,
  MarkLineComponent,
  LegacyGridContainLabel,
  SVGRenderer,
]);

export interface EChartProps {
  option: EChartsCoreOption;
  ariaLabel: string;
  className?: string;
  height?: number;
  onPointClick?: (params: ECElementEvent) => void;
}

export function EChart({ option, ariaLabel, className, height, onPointClick }: EChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const clickHandlerRef = useRef(onPointClick);

  useEffect(() => {
    clickHandlerRef.current = onPointClick;
  }, [onPointClick]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    let chart: echarts.ECharts | null = null;
    try {
      const existing = echarts.getInstanceByDom(el);
      chart =
        existing ??
        echarts.init(el, undefined, {
          renderer: 'svg',
          width: el.clientWidth > 0 ? undefined : 600,
          height: el.clientHeight > 0 ? undefined : (height ?? 300),
        });
      instanceRef.current = chart;
    } catch {
      return;
    }

    const handleClick = (params: ECElementEvent) => {
      clickHandlerRef.current?.(params);
    };
    chart.on('click', handleClick);

    const handleResize = () => {
      try {
        if (el.clientWidth > 0) {
          chart?.resize();
        }
      } catch {
        // ignora redimensionamento em ambientes sem layout (ex.: jsdom)
      }
    };

    let resizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(handleResize);
      resizeObserver.observe(el);
    } else {
      window.addEventListener('resize', handleResize);
    }

    return () => {
      resizeObserver?.disconnect();
      window.removeEventListener('resize', handleResize);
      try {
        chart?.off('click', handleClick);
        chart?.dispose();
      } catch {
        // ignora falhas ao desmontar em ambientes de teste
      }
      instanceRef.current = null;
    };
  }, [height]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart) return;
    try {
      chart.setOption(option, true);
      if (containerRef.current && containerRef.current.clientWidth > 0) {
        chart.resize();
      }
    } catch {
      // evita que erros de medição SVG no jsdom interrompam a renderização da tela
    }
  }, [option]);

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={ariaLabel}
      className={className ? `chart-box ${className}` : 'chart-box'}
      style={height ? { height: `${height}px` } : undefined}
    />
  );
}
