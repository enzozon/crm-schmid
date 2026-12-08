"use client";

import { useSyncExternalStore } from "react";

export const CONSULTA_MOVIMENTO_REDUZIDO = "(prefers-reduced-motion: reduce)";
export const CONSULTA_PONTEIRO_FINO = "(hover: hover) and (pointer: fine)";

export interface EstadoMovimento {
  reduzido: boolean;
  ponteiroFino: boolean;
}

export function lerMediaQuery(consulta: string): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  try {
    return Boolean(window.matchMedia(consulta).matches);
  } catch {
    return false;
  }
}

function criarAssinaturaMedia(consulta: string) {
  return (aoMudar: () => void) => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return () => {};
    }
    const media = window.matchMedia(consulta);
    const escutar = () => aoMudar();

    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", escutar);
      return () => media.removeEventListener("change", escutar);
    }

    if (typeof media.addListener === "function") {
      media.addListener(escutar);
      return () => media.removeListener(escutar);
    }

    return () => {};
  };
}

const assinarReduzido = criarAssinaturaMedia(CONSULTA_MOVIMENTO_REDUZIDO);
const assinarPonteiroFino = criarAssinaturaMedia(CONSULTA_PONTEIRO_FINO);

function lerReduzidoCliente(): boolean {
  return lerMediaQuery(CONSULTA_MOVIMENTO_REDUZIDO);
}

function lerPonteiroFinoCliente(): boolean {
  return lerMediaQuery(CONSULTA_PONTEIRO_FINO);
}

function lerServidor(): boolean {
  return false;
}

export function useMovimento(): EstadoMovimento {
  const reduzido = useSyncExternalStore(assinarReduzido, lerReduzidoCliente, lerServidor);
  const ponteiroFino = useSyncExternalStore(assinarPonteiroFino, lerPonteiroFinoCliente, lerServidor);

  return { reduzido, ponteiroFino };
}

export const usarMovimento = useMovimento;
