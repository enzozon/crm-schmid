import { useState, type CSSProperties } from 'react';
import type { SeguradoraBase } from '../../api/baseCorretores';
import { obterMarcaSeguradora, type SeguradoraMarca } from '../../utils/seguradoras';

export interface SeguradoraMarcaInfo {
  nome: string;
  cor: string;
  logo?: string | null;
  sigla?: string;
}

export function resolveMarcaSeguradora(
  seguradora: Pick<SeguradoraBase, 'codigo' | 'nome'>,
  mapaExterno?: Record<string, Partial<SeguradoraMarca>>,
): SeguradoraMarcaInfo {
  const base = obterMarcaSeguradora(seguradora.codigo, seguradora.nome);
  if (!mapaExterno) {
    return base;
  }
  const key = seguradora.codigo.toLowerCase();
  const ext = mapaExterno[key] ?? mapaExterno[seguradora.codigo];
  return {
    nome: ext?.nome ?? base.nome,
    cor: ext?.cor ?? base.cor,
    logo: ext?.logo ?? base.logo,
    sigla: ext?.sigla ?? base.sigla,
  };
}

interface SeguradoraLogoBoxProps {
  nome: string;
  logo?: string | null;
  sigla?: string;
  size?: 'large' | 'compact';
}

export function SeguradoraLogoBox({
  nome,
  logo,
  sigla,
  size = 'large',
}: SeguradoraLogoBoxProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const showLogo = Boolean(logo) && !imgFailed;
  const boxClass = size === 'large' ? 'base-seg-logo-large' : 'ficha-seg-logo-box';

  return (
    <span className={boxClass}>
      {showLogo && logo ? (
        <img
          src={logo}
          alt={nome}
          loading="lazy"
          onError={() => setImgFailed(true)}
        />
      ) : (
        <span className="base-seg-sigla">{sigla ?? nome.slice(0, 3).toUpperCase()}</span>
      )}
    </span>
  );
}

interface SeguradoraHeaderProps {
  seguradora: SeguradoraBase;
  marca: SeguradoraMarcaInfo;
  filtered?: boolean;
}

export function SeguradoraHeader({
  seguradora,
  marca,
  filtered = false,
}: SeguradoraHeaderProps) {
  return (
    <th
      scope="col"
      className={`base-seg-th${filtered ? ' base-seg-th-filtered' : ''}`}
      title={seguradora.nome}
      style={{ '--seg-brand-color': marca.cor } as CSSProperties}
    >
      <div
        className="base-seg-ribbon"
        style={{ backgroundColor: marca.cor }}
        aria-hidden="true"
      />
      <div className="base-seg-card-head">
        <SeguradoraLogoBox
          nome={seguradora.nome}
          logo={marca.logo}
          sigla={marca.sigla}
          size="large"
        />
        <span className="base-seg-title">{seguradora.nome}</span>
      </div>
    </th>
  );
}
