import { getSituacaoMeta, type SituacaoCodigo } from '../../api/baseCorretores';

interface SituacaoChipProps {
  situacao: SituacaoCodigo | string | null | undefined;
  seguradoraNome?: string;
  showEmpty?: boolean;
  prefix?: string | number;
}

export function SituacaoChip({
  situacao,
  seguradoraNome,
  showEmpty = false,
  prefix,
}: SituacaoChipProps) {
  const meta = getSituacaoMeta(situacao);
  if (!meta) {
    if (!showEmpty) {
      return null;
    }
    const label = prefix !== undefined ? `${prefix} sem informação` : 'Sem informação';
    return (
      <span
        className="base-chip-empty"
        title={seguradoraNome ? `${seguradoraNome}: Sem informação` : 'Sem informação'}
      >
        {label}
      </span>
    );
  }

  const text = prefix !== undefined ? `${prefix} ${meta.label}` : meta.label;
  const title = seguradoraNome ? `${seguradoraNome}: ${meta.label}` : meta.label;

  return (
    <span
      className={`base-chip-pill${meta.darkOutline ? ' base-chip-dark-outline' : ''}`}
      style={{ backgroundColor: meta.bg, color: meta.fg }}
      title={title}
    >
      {text}
    </span>
  );
}
