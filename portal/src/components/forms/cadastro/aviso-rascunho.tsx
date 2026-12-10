"use client";

import type { RefObject } from "react";
import { ShieldCheck } from "lucide-react";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { Button } from "@/components/ui/button";
import { AVISO_RASCUNHO_PARAGRAFOS, AVISO_RASCUNHO_TITULO } from "@/lib/cadastro";
import { Aviso } from "./comum";

export interface AvisoRascunhoProps {
  captcha: RefObject<TurnstileHandle | null>;
  aoToken: (token: string | null) => void;
  salvando: boolean;
  erro: string;
  aoConcordar: () => void;
  aoRecusar: () => void;
}

/** Aviso LGPD (spec 020, regra 1): texto literal; só "Concordo" cria o rascunho (D-20-2). */
export function AvisoRascunho({ captcha, aoToken, salvando, erro, aoConcordar, aoRecusar }: AvisoRascunhoProps) {
  return (
    <section
      role="region"
      aria-labelledby="aviso-rascunho-titulo"
      data-aviso-rascunho="aberto"
      className="space-y-4 rounded-xs border border-dourado/50 bg-fundo p-5"
    >
      <div className="flex items-start gap-2.5">
        <ShieldCheck aria-hidden="true" className="mt-1 size-4 shrink-0 text-dourado" />
        <h3 id="aviso-rascunho-titulo" className="text-[0.9375rem] font-semibold text-tinta">
          {AVISO_RASCUNHO_TITULO}
        </h3>
      </div>
      <div className="space-y-3 text-sm leading-6 text-tinta-2">
        {AVISO_RASCUNHO_PARAGRAFOS.map((p) => (
          <p key={p.slice(0, 32)}>{p}</p>
        ))}
      </div>
      <Turnstile ref={captcha} action="rascunho" onToken={aoToken} />
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" onClick={aoRecusar} disabled={salvando} className="w-full sm:w-auto">
          Continuar sem salvar
        </Button>
        <Button type="button" onClick={aoConcordar} disabled={salvando} className="w-full sm:w-auto">
          {salvando ? "Salvando…" : "Concordo e continuar"}
        </Button>
      </div>
      <div aria-live="polite">{erro && <Aviso tom="erro">{erro}</Aviso>}</div>
    </section>
  );
}
