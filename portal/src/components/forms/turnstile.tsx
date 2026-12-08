"use client";

import { useEffect, useImperativeHandle, useRef, type Ref } from "react";

// Site key pública (não é segredo). Em dev, NEXT_PUBLIC_TURNSTILE_SITE_KEY pode usar a chave de teste da Cloudflare.
const SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || "0x4AAAAAAGkvYTgTb0V5vZRb";
const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

type Api = {
  render: (el: HTMLElement, opcoes: Record<string, unknown>) => string;
  reset: (id: string) => void;
  remove: (id: string) => void;
};
declare global {
  interface Window { turnstile?: Api }
}

let carregando: Promise<Api> | null = null;
function carregar(): Promise<Api> {
  carregando ??= new Promise<Api>((ok, falha) => {
    if (window.turnstile) return ok(window.turnstile);
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.async = true;
    script.onload = () => (window.turnstile ? ok(window.turnstile) : falha(new Error("turnstile")));
    script.onerror = () => { carregando = null; script.remove(); falha(new Error("turnstile")); };
    document.head.appendChild(script);
  });
  return carregando;
}

export type TurnstileHandle = { reset: () => void };

/** Widget do Turnstile. O token é de uso único: depois de cada envio, chame `reset()`. */
export function Turnstile({ action, onToken, onFalha, ref }: {
  action: string;
  onToken: (token: string | null) => void;
  onFalha?: () => void;
  ref?: Ref<TurnstileHandle>;
}) {
  const caixa = useRef<HTMLDivElement>(null);
  const widget = useRef<string | null>(null);
  const callbacks = useRef({ onToken, onFalha });
  useEffect(() => { callbacks.current = { onToken, onFalha }; });

  useImperativeHandle(ref, () => ({
    reset: () => {
      callbacks.current.onToken(null);
      if (widget.current) window.turnstile?.reset(widget.current);
    },
  }), []);

  useEffect(() => {
    let vivo = true;
    carregar().then(api => {
      if (!vivo || !caixa.current) return;
      widget.current = api.render(caixa.current, {
        sitekey: SITE_KEY,
        action,
        language: "pt-br",
        callback: (token: string) => callbacks.current.onToken(token),
        "expired-callback": () => callbacks.current.onToken(null),
        "error-callback": () => { callbacks.current.onToken(null); callbacks.current.onFalha?.(); },
      });
    }, () => vivo && callbacks.current.onFalha?.());
    return () => {
      vivo = false;
      if (widget.current) window.turnstile?.remove(widget.current);
      widget.current = null;
    };
  }, [action]);

  return <div ref={caixa} className="min-h-[65px]" />;
}
