import { useState, type CSSProperties } from 'react';
import type { SeguradoraBase } from '../../api/baseCorretores';
import { SEGURADORA_MARCA } from '../../utils/seguradoras';

export interface SeguradoraMarcaInfo {
  cor: string;
  logo?: string | null;
  sigla?: string;
}

const COR_PADRAO = '#3f4753';

// Siglas (e cor de reserva) usadas quando o logo não carrega
const MARCA_FALLBACK: Record<string, SeguradoraMarcaInfo> = {
  bradesco: { cor: '#cc092f', sigla: 'BRA' },
  suhai: { cor: '#16a34a', sigla: 'SUH' },
  ezze: { cor: '#00a896', sigla: 'EZZ' },
  excelsior: { cor: '#1d4ed8', sigla: 'EXC' },
  justos: { cor: '#7c3aed', sigla: 'JUS' },
  mapfre: { cor: '#d81e05', sigla: 'MAP' },
  pottencial: { cor: '#f97316', sigla: 'POT' },
  darwin: { cor: '#0ea5e9', sigla: 'DAR' },
  sompo: { cor: '#dc2626', sigla: 'SOM' },
  youse: { cor: '#ec4899', sigla: 'YOU' },
  zurich: { cor: '#003399', sigla: 'ZUR' },
  axa: { cor: '#00008f', sigla: 'AXA' },
  metlife: { cor: '#007abc', sigla: 'MET' },
};

export function resolveMarcaSeguradora(
  seguradora: SeguradoraBase,
  mapaExterno: Record<string, { cor?: string; logo?: string; sigla?: string; nome?: string }> = SEGURADORA_MARCA,
): SeguradoraMarcaInfo {
  const key = seguradora.codigo.toLowerCase();
  const ext = mapaExterno[key] ?? mapaExterno[seguradora.codigo];
  const fb = MARCA_FALLBACK[key];
  return {
    cor: ext?.cor ?? fb?.cor ?? COR_PADRAO,
    logo: ext?.logo ?? null,
    sigla: ext?.sigla ?? fb?.sigla ?? seguradora.nome.slice(0, 3).toUpperCase(),
  };
}

interface SeguradoraHeaderProps {
  seguradora: SeguradoraBase;
  marca: SeguradoraMarcaInfo;
}

export function SeguradoraHeader({ seguradora, marca }: SeguradoraHeaderProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const showLogo = Boolean(marca.logo) && !imgFailed;

  return (
    <th
      scope="col"
      className="base-seg-th"
      title={seguradora.nome}
      style={{ '--seg-brand-color': marca.cor } as CSSProperties}
    >
      <div className="base-seg-th-inner">
        {showLogo && marca.logo ? (
          <img
            src={marca.logo}
            alt={seguradora.nome}
            className="base-seg-logo"
            loading="lazy"
            onError={() => setImgFailed(true)}
          />
        ) : (
          <span className="base-seg-sigla">{marca.sigla ?? seguradora.nome}</span>
        )}
      </div>
    </th>
  );
}
