"use client";

import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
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

const CURVA_SAIDA = "cubic-bezier(0.23, 1, 0.32, 1)";

// CSS + IntersectionObserver em vez do Motion: tira ~33 KB gzip do JS da home.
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
  const [visivel, setVisivel] = useState(false);

  useEffect(() => {
    if (reduzido) return;
    const alvo = ref.current;
    if (!alvo || typeof IntersectionObserver !== "function") {
      setVisivel(true);
      return;
    }
    const observador = new IntersectionObserver((entradas) => {
      if (entradas.some((e) => e.isIntersecting)) {
        setVisivel(true);
        observador.disconnect();
      }
    });
    observador.observe(alvo);
    return () => observador.disconnect();
  }, [reduzido]);

  const Tag = as as "div";

  if (reduzido) {
    return (
      <Tag data-revelar="reduzido" className={cn(className)}>
        {children}
      </Tag>
    );
  }

  return (
    <Tag
      ref={ref}
      data-revelar="animado"
      style={{
        opacity: visivel ? 1 : 0,
        transform: visivel ? "none" : `translateY(${deslocamento}px)`,
        transition: `opacity ${duracao}s ${CURVA_SAIDA} ${atraso}s, transform ${duracao}s ${CURVA_SAIDA} ${atraso}s`,
      }}
      className={cn(className)}
    >
      {children}
    </Tag>
  );
}
