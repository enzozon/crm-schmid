"use client";

import type { ReactNode } from "react";
import { motion } from "motion/react";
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

const CURVA_SAIDA: [number, number, number, number] = [0.23, 1, 0.32, 1];

const ELEMENTOS_MOTION = {
  div: motion.div,
  section: motion.section,
  article: motion.article,
  li: motion.li,
} as const;

export function Revelar({
  children,
  atraso = 0,
  duracao = 0.45,
  deslocamento = 16,
  className,
  as = "div",
}: RevelarProps) {
  const { reduzido } = usarMovimento();

  if (reduzido) {
    const Tag = as;
    return (
      <Tag data-revelar="reduzido" className={cn(className)}>
        {children}
      </Tag>
    );
  }

  const MotionTag = ELEMENTOS_MOTION[as];
  return (
    <MotionTag
      data-revelar="animado"
      initial={{ opacity: 0, y: deslocamento }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: "some" }}
      transition={{ duration: duracao, delay: atraso, ease: CURVA_SAIDA }}
      className={cn(className)}
    >
      {children}
    </MotionTag>
  );
}
