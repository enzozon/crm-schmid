interface SparklineProps {
  values: number[];
  ariaLabel?: string;
}

export function Sparkline({ values, ariaLabel = 'Tendência do prêmio aceito' }: SparklineProps) {
  if (values.length < 2) {
    return <span className="chart-note">—</span>;
  }

  const width = 92;
  const height = 24;
  const max = Math.max(...values);
  const min = Math.min(...values);

  const points = values.map((val, idx) => {
    const x = 2 + (idx * (width - 4)) / (values.length - 1);
    const ratio = max === min ? 0.5 : (val - min) / (max - min);
    const y = height - 3 - ratio * (height - 6);
    return [x, y] as const;
  });

  const path = points
    .map(([x, y], idx) => `${idx === 0 ? 'M' : 'L'}${x.toFixed(1)} ${y.toFixed(1)}`)
    .join(' ');
  const last = points[points.length - 1]!;

  return (
    <svg
      className="sparkline-svg"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={ariaLabel}
    >
      <path d={path} fill="none" stroke="var(--schmid-dourado)" strokeWidth="1.7" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill="var(--schmid-dourado)" />
    </svg>
  );
}
