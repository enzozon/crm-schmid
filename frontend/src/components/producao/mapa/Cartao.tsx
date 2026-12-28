import { useEffect, useRef, type ReactNode } from 'react';

/** Cartão sobre o mapa (no celular, embaixo dele): nunca cobre a logo e os créditos do Google. */
export function Cartao({
  titulo,
  nome = titulo,
  sub,
  focar,
  fechar,
  children,
}: {
  titulo: string;
  /** Nome acessível do cartão, quando diz mais que o título. */
  nome?: string;
  sub?: string;
  focar: boolean;
  fechar: () => void;
  children: ReactNode;
}) {
  const topo = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focar) topo.current?.focus();
  }, [focar, titulo]);
  return (
    <section
      className="google-cartao"
      aria-label={nome}
      onKeyDown={(e) => {
        if (e.key === 'Escape') fechar();
      }}
    >
      <div className="google-cartao-topo">
        <h3 ref={topo} tabIndex={-1}>
          {titulo}
        </h3>
        <button type="button" className="btn btn-ghost btn-sm" onClick={fechar}>
          Fechar
        </button>
      </div>
      {sub && <p className="kpi-sub">{sub}</p>}
      {children}
    </section>
  );
}
