import { useEffect, useState } from 'react';
import type { Map as MapaGL } from 'maplibre-gl';
import type { RegioesProducao } from '../../../api/producao';
import { exportar } from './png';

export function ExportarPng({
  map,
  dados,
  pontos,
}: {
  map: MapaGL | undefined;
  dados: RegioesProducao;
  pontos: boolean;
}) {
  const [estado, setEstado] = useState<'pronto' | 'exportando' | 'erro'>('pronto');
  useEffect(() => {
    if (map && estado === 'exportando')
      return exportar(map, dados, pontos, (ok) => setEstado(ok ? 'pronto' : 'erro'));
  }, [map, dados, pontos, estado]);
  return (
    <>
      <button
        type="button"
        disabled={!map || estado === 'exportando'}
        className="btn btn-secondary btn-sm"
        onClick={() => setEstado('exportando')}
      >
        Exportar PNG
      </button>
      {estado === 'erro' && <span role="alert">Não foi possível gerar o PNG.</span>}
    </>
  );
}
