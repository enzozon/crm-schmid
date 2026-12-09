"use client";

import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";
import {
  EVENTO_TEMA,
  aplicarTema,
  gravarTema,
  lerTema,
  lerTemaNoDocumento,
  temaInicial,
  type Tema,
} from "@/lib/tema";

function inscreverTema(aoMudar: () => void) {
  const aoAlterarTema = () => aoMudar();
  const aoAlterarStorage = (evento: StorageEvent) => {
    if (evento.key !== null && evento.key !== "tema") return;
    const salvo = lerTema();
    const prefereEscuro =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    aplicarTema(temaInicial(prefereEscuro, salvo));
    aoMudar();
  };

  window.addEventListener(EVENTO_TEMA, aoAlterarTema);
  window.addEventListener("storage", aoAlterarStorage);

  const media =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)")
      : null;

  const aoAlterarAparelho = (evento: MediaQueryListEvent) => {
    if (lerTema() !== null) return;
    aplicarTema(temaInicial(evento.matches, null));
    aoMudar();
  };

  media?.addEventListener("change", aoAlterarAparelho);

  return () => {
    window.removeEventListener(EVENTO_TEMA, aoAlterarTema);
    window.removeEventListener("storage", aoAlterarStorage);
    media?.removeEventListener("change", aoAlterarAparelho);
  };
}

function obterTemaCliente(): Tema {
  return lerTemaNoDocumento();
}

function obterTemaServidor(): Tema | null {
  return null;
}

export function ThemeToggle() {
  const tema = useSyncExternalStore(inscreverTema, obterTemaCliente, obterTemaServidor);
  const escuro = tema === "escuro";
  const rotulo = escuro ? "Ativar modo claro" : "Ativar modo escuro";

  function alternar() {
    const proximo: Tema = escuro ? "claro" : "escuro";
    gravarTema(proximo);
    aplicarTema(proximo);
    window.dispatchEvent(new Event(EVENTO_TEMA));
  }

  return (
    <button
      type="button"
      onClick={alternar}
      aria-pressed={escuro}
      aria-label={rotulo}
      title={rotulo}
      className="inline-flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-xs border border-linha bg-superficie/70 text-tinta-2 transition-[background-color,border-color,color,transform] duration-150 ease-out hover:border-dourado hover:bg-superficie hover:text-tinta active:scale-[0.95]"
    >
      {escuro ? (
        <Sun aria-hidden="true" className="size-[1.125rem] stroke-[1.75] text-dourado" />
      ) : (
        <Moon aria-hidden="true" className="size-[1.125rem] stroke-[1.75]" />
      )}
    </button>
  );
}
