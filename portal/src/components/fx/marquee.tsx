"use client";

import type { CSSProperties, FocusEvent, ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { usarMovimento } from "./usar-movimento";

export interface MarqueeItem {
  id: string;
  nome: string;
  conteudo: ReactNode;
}

export interface MarqueeProps {
  itens: readonly MarqueeItem[];
  /** Velocidade relativa da faixa (padrão: 40 ≈ ciclo de 30s). Valores maiores correm mais rápido. */
  velocidade?: number;
  pausarNoHover?: boolean;
  onSelecionar?: (id: string) => void;
  rotulo?: string;
  className?: string;
  itemClassName?: string;
}

export function calcularDuracaoMarquee(velocidade = 40): number {
  const segura = Number.isFinite(velocidade) && velocidade > 0 ? velocidade : 40;
  return Math.max(10, Math.min(90, Math.round(1200 / segura)));
}

export function Marquee({
  itens,
  velocidade = 40,
  pausarNoHover = true,
  onSelecionar,
  rotulo = "Itens em destaque",
  className,
  itemClassName,
}: MarqueeProps) {
  const { reduzido, ponteiroFino } = usarMovimento();
  const [pausadoPorFoco, setPausadoPorFoco] = useState(false);
  const [pausadoPorHover, setPausadoPorHover] = useState(false);
  const raizRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = raizRef.current;
    if (!el || typeof el.addEventListener !== "function") return;

    const aoEntrarFoco = () => setPausadoPorFoco(true);
    const aoSairFoco = (evento: globalThis.FocusEvent) => {
      const proximo = evento.relatedTarget as Node | null;
      if (!proximo || !el.contains(proximo)) {
        setPausadoPorFoco(false);
      }
    };

    el.addEventListener("focusin", aoEntrarFoco);
    el.addEventListener("focusout", aoSairFoco);
    return () => {
      el.removeEventListener("focusin", aoEntrarFoco);
      el.removeEventListener("focusout", aoSairFoco);
    };
  }, []);

  const pausado = reduzido || pausadoPorFoco || (pausarNoHover && ponteiroFino && pausadoPorHover);
  const duracao = calcularDuracaoMarquee(velocidade);

  const aoFocus = () => setPausadoPorFoco(true);
  const aoBlur = (evento: FocusEvent<HTMLDivElement>) => {
    const proximo = evento.relatedTarget as Node | null;
    if (!proximo || !evento.currentTarget?.contains?.(proximo)) {
      setPausadoPorFoco(false);
    }
  };

  const aoEntrarMouse = () => {
    if (pausarNoHover && ponteiroFino) setPausadoPorHover(true);
  };
  const aoSairMouse = () => {
    if (pausadoPorHover) setPausadoPorHover(false);
  };

  const classeBotao = cn(
    "inline-flex min-h-14 shrink-0 cursor-pointer items-center justify-center gap-2.5 rounded-xs border border-linha bg-superficie/85 px-5 py-3 text-sm font-medium text-tinta transition-[transform,border-color,background-color] duration-150 ease-out active:scale-[0.97]",
    ponteiroFino && "hover:border-dourado hover:bg-superficie",
    itemClassName,
  );

  if (reduzido) {
    return (
      <div
        ref={raizRef}
        role="region"
        aria-label={rotulo}
        data-marquee="estatico"
        data-pausado="true"
        onFocus={aoFocus}
        onBlur={aoBlur}
        className={cn("fx-marquee w-full", className)}
      >
        <div className="flex flex-wrap items-center justify-center gap-3">
          {itens.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-label={item.nome}
              onClick={() => onSelecionar?.(item.id)}
              className={classeBotao}
            >
              {item.conteudo}
            </button>
          ))}
        </div>
      </div>
    );
  }

  const estiloTrilha = {
    "--fx-marquee-duracao": `${duracao}s`,
    animationPlayState: pausado ? "paused" : "running",
  } as CSSProperties;

  return (
    <div
      ref={raizRef}
      role="region"
      aria-label={rotulo}
      data-marquee="animado"
      data-pausado={pausado ? "true" : "false"}
      data-pausar-hover={pausarNoHover && ponteiroFino ? "true" : "false"}
      onFocus={aoFocus}
      onBlur={aoBlur}
      onMouseEnter={aoEntrarMouse}
      onMouseLeave={aoSairMouse}
      className={cn("fx-marquee fx-marquee-mascara relative w-full overflow-hidden py-1", className)}
    >
      <div className="fx-marquee-trilha" style={estiloTrilha}>
        <div className="flex shrink-0 items-center gap-3 pr-3">
          {itens.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-label={item.nome}
              onClick={() => onSelecionar?.(item.id)}
              className={classeBotao}
            >
              {item.conteudo}
            </button>
          ))}
        </div>
        <div aria-hidden="true" className="flex shrink-0 items-center gap-3 pr-3">
          {itens.map((item) => (
            <button
              key={`copia-${item.id}`}
              type="button"
              tabIndex={-1}
              aria-label={item.nome}
              onClick={() => onSelecionar?.(item.id)}
              className={classeBotao}
            >
              {item.conteudo}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
