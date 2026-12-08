"use client";

import type { CSSProperties } from "react";
import { cn } from "@/lib/utils";
import { usarMovimento } from "./usar-movimento";

export interface BorderBeamProps {
  ativo?: boolean;
  /** Duração de uma volta completa em segundos (padrão: 6). */
  duracao?: number;
  /** Atraso inicial em segundos (padrão: 0). */
  atraso?: number;
  /** Espessura da borda iluminada em pixels (padrão: 1.5). */
  espessura?: number;
  className?: string;
}

export function BorderBeam({
  ativo = true,
  duracao = 6,
  atraso = 0,
  espessura = 1.5,
  className,
}: BorderBeamProps) {
  const { reduzido } = usarMovimento();

  if (!ativo) return null;

  if (reduzido) {
    return (
      <span
        aria-hidden="true"
        data-beam="estatico"
        className={cn(
          "pointer-events-none absolute inset-0 z-20 rounded-[inherit] border-[1.5px] border-acao",
          className,
        )}
      />
    );
  }

  const estilo = {
    "--fx-beam-duracao": `${duracao}s`,
    "--fx-beam-atraso": `${atraso}s`,
    "--fx-beam-espessura": `${espessura}px`,
  } as CSSProperties;

  return (
    <span
      aria-hidden="true"
      data-beam="ativo"
      style={estilo}
      className={cn(
        "fx-border-beam pointer-events-none absolute inset-0 z-20 overflow-hidden rounded-[inherit]",
        className,
      )}
    >
      <span className="fx-border-beam-feixe absolute left-1/2 top-1/2 aspect-square w-[220%]" />
    </span>
  );
}
