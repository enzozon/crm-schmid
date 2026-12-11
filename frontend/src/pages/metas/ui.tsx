import type { ReactNode } from 'react';

/** Esqueleto no formato da tela: o leitor de tela ouve só o rótulo. */
export function Carregando({ rotulo, alturas = [120, 220] }: { rotulo: string; alturas?: number[] }) {
  return (
    <div className="skeleton-stack" role="status" aria-live="polite">
      <span className="sr-only">{rotulo}</span>
      {alturas.map((h, i) => (
        <div key={i} className="skeleton-block" style={{ height: h }} aria-hidden="true" />
      ))}
    </div>
  );
}

export function EstadoVazio({
  icone,
  titulo,
  desc,
  children,
}: {
  icone: ReactNode;
  titulo: string;
  desc: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state mp-estado">
      <span className="mp-estado-icone" aria-hidden="true">
        {icone}
      </span>
      <h2 className="empty-title">{titulo}</h2>
      <p className="empty-desc">{desc}</p>
      {children}
    </div>
  );
}

/** Barra de progresso decorativa: o número ao lado já diz o valor. */
export function Barra({ pct, cor }: { pct: number; cor?: string }) {
  const largura = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0));
  return (
    <span className="mp-barra" aria-hidden="true">
      <span className={cor ? `mp-fill-${cor}` : undefined} style={{ width: `${largura}%` }} />
    </span>
  );
}
