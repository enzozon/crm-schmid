export function LegendaSeries({ itens }: { itens: [nome: string, cor: string, linha?: boolean][] }) {
  return (
    <div className="chart-legend">
      {itens.map(([nome, cor, linha]) => (
        <span className="chart-legend-item" key={nome}>
          <span
            className={linha ? 'just-legenda-linha' : 'chart-legend-swatch'}
            style={linha ? { borderColor: cor } : { background: cor }}
            aria-hidden="true"
          />
          <span>{nome}</span>
        </span>
      ))}
    </div>
  );
}
