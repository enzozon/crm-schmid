import type { ReferenciasProducao } from '../../api/producao';
import { formatarData } from '../../utils/documentos';

/** Datas dos snapshots ativos Mapa/BI, da mais recente para a mais antiga. */
export function listarReferenciasPel(referencias: ReferenciasProducao | null): string[] {
  if (!referencias) return [];
  const datas = new Set([...referencias.mapa, ...referencias.bi].map((r) => r.referencia));
  return Array.from(datas).sort((a, b) => b.localeCompare(a));
}

export function SeletorReferencia({
  id,
  referencias,
  valor,
  onChange,
}: {
  id: string;
  referencias: string[];
  valor: string;
  onChange: (referencia: string) => void;
}) {
  if (referencias.length === 0) return null;
  return (
    <div>
      <label htmlFor={id} className="sr-only">
        Referência Mapa/BI
      </label>
      <select
        id={id}
        aria-label="Referência Mapa/BI"
        className="select prod-select"
        value={valor}
        onChange={(e) => onChange(e.target.value)}
      >
        {referencias.map((ref, i) => (
          <option key={ref} value={ref}>
            Mapa/BI · {formatarData(ref)}
            {i === 0 ? ' (mais recente)' : ''}
          </option>
        ))}
      </select>
    </div>
  );
}
