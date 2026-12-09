"use client";

import type { CSSProperties, ReactNode } from "react";
import { useEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { usarMovimento } from "./usar-movimento";

export type TagRevelar = "div" | "section" | "article" | "li";

export interface RevelarProps {
  children: ReactNode;
  /** Atraso em segundos (padrão: 0). Use 0.04–0.08 para stagger suave. */
  atraso?: number;
  /** Duração em segundos (padrão: 0.45). */
  duracao?: number;
  /** Deslocamento vertical inicial em px (padrão: 16). */
  deslocamento?: number;
  className?: string;
  as?: TagRevelar;
}

// CSS + IntersectionObserver em vez do Motion: tira ~33 KB gzip do JS da home.
// O conteúdo sai visível no HTML estático; só ocultamos no cliente elementos abaixo
// da dobra após o mount para não sumir sem JS nem quando o bundle falha.
export function Revelar({
  children,
  atraso = 0,
  duracao = 0.45,
  deslocamento = 16,
  className,
  as = "div",
}: RevelarProps) {
  const { reduzido } = usarMovimento();
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const alvo = ref.current;
    if (!alvo) return;

    if (reduzido) {
      if (alvo.dataset) delete alvo.dataset.revelarEstado;
      return;
    }

    if (typeof IntersectionObserver !== "function") return;
    if (alvo.dataset?.revelarEstado === "revelado") return;

    const alturaViewport = typeof window !== "undefined" ? window.innerHeight : 0;
    const rect =
      typeof alvo.getBoundingClientRect === "function" ? alvo.getBoundingClientRect() : null;

    // Elementos já acima ou dentro da dobra inicial ficam visíveis sem flash.
    if (
      alvo.dataset?.revelarEstado !== "aguardando" &&
      rect &&
      (alturaViewport <= 0 || rect.top < alturaViewport)
    ) {
      return;
    }

    if (alvo.dataset) {
      alvo.dataset.revelarEstado = "aguardando";
    }

    const observador = new IntersectionObserver((entradas) => {
      const entrouOuPassou = entradas.some(
        (entrada) =>
          entrada.isIntersecting ||
          (Boolean(entrada.boundingClientRect) &&
            typeof window !== "undefined" &&
            window.innerHeight > 0 &&
            entrada.boundingClientRect.top < window.innerHeight),
      );
      if (entrouOuPassou) {
        if (alvo.dataset) {
          alvo.dataset.revelarEstado = "revelado";
        }
        observador.disconnect();
      }
    });

    observador.observe(alvo);
    return () => observador.disconnect();
  }, [reduzido]);

  const Tag = as as "div";

  if (reduzido) {
    return (
      <Tag ref={ref} data-revelar="reduzido" className={cn(className)}>
        {children}
      </Tag>
    );
  }

  const estilo = {
    "--fx-revelar-deslocamento": `${deslocamento}px`,
    "--fx-revelar-duracao": `${duracao}s`,
    "--fx-revelar-atraso": `${atraso}s`,
  } as CSSProperties;

  return (
    <Tag
      ref={ref}
      data-revelar="animado"
      style={estilo}
      className={cn("fx-revelar", className)}
    >
      {children}
    </Tag>
  );
}
