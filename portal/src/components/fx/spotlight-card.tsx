"use client";

import type { CSSProperties, HTMLAttributes, PointerEvent } from "react";
import { useState } from "react";
import { motion, useMotionValue, useSpring } from "motion/react";
import { cn } from "@/lib/utils";
import { usarMovimento } from "./usar-movimento";

export interface SpotlightCardProps extends HTMLAttributes<HTMLDivElement> {
  /** Cor CSS do halo luminoso (padrão: var(--dourado-brilho)). */
  corBrilho?: string;
  /** Raio do foco de luz em pixels (padrão: 280). */
  raio?: number;
}

const MOLA_SPOTLIGHT = { stiffness: 260, damping: 28, mass: 0.4 };

export function SpotlightCard({
  children,
  className,
  corBrilho = "var(--dourado-brilho)",
  raio = 280,
  onPointerMove,
  onPointerEnter,
  onPointerLeave,
  ...props
}: SpotlightCardProps) {
  const { reduzido, ponteiroFino } = usarMovimento();
  const ativo = ponteiroFino && !reduzido;
  const [visivel, setVisivel] = useState(false);

  const mouseX = useMotionValue(-raio);
  const mouseY = useMotionValue(-raio);
  const x = useSpring(mouseX, MOLA_SPOTLIGHT);
  const y = useSpring(mouseY, MOLA_SPOTLIGHT);

  function atualizarPosicao(evento: PointerEvent<HTMLDivElement>) {
    const rect = evento.currentTarget.getBoundingClientRect();
    mouseX.set(evento.clientX - rect.left);
    mouseY.set(evento.clientY - rect.top);
  }

  function aoEntrar(evento: PointerEvent<HTMLDivElement>) {
    if (ativo) {
      atualizarPosicao(evento);
      setVisivel(true);
    }
    onPointerEnter?.(evento);
  }

  function aoMover(evento: PointerEvent<HTMLDivElement>) {
    if (ativo) {
      atualizarPosicao(evento);
      if (!visivel) setVisivel(true);
    }
    onPointerMove?.(evento);
  }

  function aoSair(evento: PointerEvent<HTMLDivElement>) {
    if (visivel) setVisivel(false);
    onPointerLeave?.(evento);
  }

  const estiloHalo: CSSProperties = {
    width: raio * 2,
    height: raio * 2,
    marginLeft: -raio,
    marginTop: -raio,
    background: `radial-gradient(circle, ${corBrilho} 0%, transparent 70%)`,
  };

  return (
    <div
      data-spotlight={ativo ? "ativo" : "inativo"}
      onPointerEnter={ativo ? aoEntrar : onPointerEnter}
      onPointerMove={ativo ? aoMover : onPointerMove}
      onPointerLeave={ativo ? aoSair : onPointerLeave}
      className={cn(
        "fx-spotlight-card relative overflow-hidden rounded-xs border border-linha bg-superficie",
        className,
      )}
      {...props}
    >
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-dourado/35 to-transparent"
      />
      {ativo ? (
        <motion.div
          aria-hidden="true"
          data-spotlight-halo="true"
          style={{ x, y, ...estiloHalo }}
          className={cn(
            "pointer-events-none absolute left-0 top-0 rounded-full transition-opacity duration-200 ease-out",
            visivel ? "opacity-100" : "opacity-0",
          )}
        />
      ) : null}
      <div className="relative z-10 h-full">{children}</div>
    </div>
  );
}
