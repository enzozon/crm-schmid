"use client";

import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/utils";
import { BorderBeam } from "./border-beam";
import { SpotlightCard, type SpotlightCardProps } from "./spotlight-card";

export interface BentoProps extends HTMLAttributes<HTMLDivElement> {
  colunas?: 2 | 3 | 6;
}

const GRADE_COLUNAS: Record<NonNullable<BentoProps["colunas"]>, string> = {
  2: "lg:grid-cols-2",
  3: "lg:grid-cols-3",
  6: "lg:grid-cols-6",
};

function BentoRaiz({ colunas = 6, className, children, ...props }: BentoProps) {
  return (
    <div
      data-bento="grade"
      className={cn("grid grid-cols-1 gap-4 md:grid-cols-2", GRADE_COLUNAS[colunas], className)}
      {...props}
    >
      {children}
    </div>
  );
}

export interface BentoItemProps extends Omit<SpotlightCardProps, "title"> {
  colunas?: 1 | 2 | 3 | 4 | 6;
  linhas?: 1 | 2;
  destaque?: boolean;
  selo?: string;
  titulo?: string;
  descricao?: string;
  icone?: ReactNode;
}

const SPAN_COLUNAS: Record<NonNullable<BentoItemProps["colunas"]>, string> = {
  1: "lg:col-span-1",
  2: "lg:col-span-2",
  3: "lg:col-span-3",
  4: "md:col-span-2 lg:col-span-4",
  6: "md:col-span-2 lg:col-span-6",
};

const SPAN_LINHAS: Record<NonNullable<BentoItemProps["linhas"]>, string> = {
  1: "lg:row-span-1",
  2: "lg:row-span-2",
};

export function BentoItem({
  colunas = 2,
  linhas = 1,
  destaque = false,
  selo,
  titulo,
  descricao,
  icone,
  className,
  children,
  ...props
}: BentoItemProps) {
  const temCabecalho = Boolean(icone || selo || titulo || descricao);

  return (
    <SpotlightCard
      data-bento="item"
      className={cn("min-w-0", SPAN_COLUNAS[colunas], SPAN_LINHAS[linhas], className)}
      {...props}
    >
      {destaque ? <BorderBeam ativo /> : null}
      <div className="flex h-full flex-col justify-between gap-5 p-6">
        {temCabecalho ? (
          <div className="space-y-3">
            {icone || selo ? (
              <div className="flex items-center justify-between gap-3">
                {icone ? (
                  <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-xs border border-linha bg-superficie-2/80 text-dourado">
                    {icone}
                  </span>
                ) : (
                  <span />
                )}
                {selo ? (
                  <span className="inline-flex items-center rounded-xs border border-linha bg-fundo/70 px-2 py-0.5 text-[11px] font-medium uppercase tracking-[0.08em] text-tinta-suave">
                    {selo}
                  </span>
                ) : null}
              </div>
            ) : null}
            {titulo ? <h3 className="t-h3 text-tinta">{titulo}</h3> : null}
            {descricao ? <p className="text-sm leading-relaxed text-tinta-2">{descricao}</p> : null}
          </div>
        ) : null}
        {children}
      </div>
    </SpotlightCard>
  );
}

export const Bento = Object.assign(BentoRaiz, { Item: BentoItem });
