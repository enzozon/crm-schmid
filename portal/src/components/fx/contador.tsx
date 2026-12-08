"use client";

import { useEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { usarMovimento } from "./usar-movimento";

export interface ContadorProps {
  ate: number;
  de?: number;
  prefixo?: string;
  sufixo?: string;
  /** Duração da contagem em milissegundos (padrão: 1100). */
  duracao?: number;
  formatar?: (valor: number) => string;
  className?: string;
}

function formatarPadrao(valor: number): string {
  return Math.round(valor).toLocaleString("pt-BR");
}

function facilidadeSaidaCubica(t: number): number {
  return 1 - Math.pow(1 - t, 3);
}

export function Contador({
  ate,
  de = 0,
  prefixo = "",
  sufixo = "",
  duracao = 1100,
  formatar = formatarPadrao,
  className,
}: ContadorProps) {
  const { reduzido } = usarMovimento();
  const raizRef = useRef<HTMLSpanElement>(null);
  const textoFinal = `${prefixo}${formatar(ate)}${sufixo}`;

  useEffect(() => {
    const el = raizRef.current;
    if (!el || reduzido) return;
    if (typeof window === "undefined" || typeof window.requestAnimationFrame !== "function") {
      return;
    }

    let rafId = 0;
    let cancelado = false;

    const animar = () => {
      const inicio = performance.now();
      const duracaoSegura = Math.max(120, duracao);

      const passo = (agora: number) => {
        if (cancelado) return;
        const progresso = Math.min(1, (agora - inicio) / duracaoSegura);
        const atual = de + (ate - de) * facilidadeSaidaCubica(progresso);
        el.textContent = `${prefixo}${formatar(atual)}${sufixo}`;
        if (progresso < 1) {
          rafId = window.requestAnimationFrame(passo);
        } else {
          el.textContent = textoFinal;
        }
      };

      el.textContent = `${prefixo}${formatar(de)}${sufixo}`;
      rafId = window.requestAnimationFrame(passo);
    };

    if (typeof IntersectionObserver !== "function") {
      animar();
      return () => {
        cancelado = true;
        if (rafId) window.cancelAnimationFrame(rafId);
      };
    }

    const observador = new IntersectionObserver(
      (entradas) => {
        if (entradas.some((entrada) => entrada.isIntersecting)) {
          observador.disconnect();
          animar();
        }
      },
      { threshold: 0.2 },
    );
    observador.observe(el);

    return () => {
      cancelado = true;
      observador.disconnect();
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [ate, de, duracao, formatar, prefixo, reduzido, sufixo, textoFinal]);

  return (
    <span
      ref={raizRef}
      aria-label={textoFinal}
      data-contador={reduzido ? "estatico" : "animado"}
      className={cn("tabular-nums", className)}
    >
      {textoFinal}
    </span>
  );
}
