export type Tema = "claro" | "escuro";
export type FonteDisplay = "a" | "b";

export const CHAVE_TEMA = "tema";
export const EVENTO_TEMA = "schmid:tema";

export function temaInicial(prefereEscuro: boolean, salvo: Tema | null): Tema {
  if (salvo === "claro" || salvo === "escuro") return salvo;
  return prefereEscuro ? "escuro" : "claro";
}

export function lerTema(): Tema | null {
  if (typeof window === "undefined") return null;
  try {
    const valor = window.localStorage.getItem(CHAVE_TEMA);
    return valor === "claro" || valor === "escuro" ? valor : null;
  } catch {
    return null;
  }
}

export function gravarTema(t: Tema): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(CHAVE_TEMA, t);
  } catch {
    // Ambientes com armazenamento bloqueado mantêm apenas o estado em memória.
  }
}

export function aplicarTema(t: Tema): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.tema = t;
  document.documentElement.style.colorScheme = t === "escuro" ? "dark" : "light";
}

export function lerTemaNoDocumento(): Tema {
  if (typeof document === "undefined") return "claro";
  const atual = document.documentElement.dataset.tema;
  if (atual === "claro" || atual === "escuro") return atual;
  const prefereEscuro =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  return temaInicial(prefereEscuro, lerTema());
}

// Script inline executado no <head> antes da primeira pintura para evitar flash de tema (FOUC)
// e aplicar a fonte display de prévia (?fonte=a|b) sem gravar nada em storage.
export const SCRIPT_TEMA_INICIAL =
  '(function(){var d=document.documentElement;try{var s=localStorage.getItem("tema");var t=s==="claro"||s==="escuro"?s:(matchMedia("(prefers-color-scheme: dark)").matches?"escuro":"claro");d.dataset.tema=t;d.style.colorScheme=t==="escuro"?"dark":"light";}catch(e){d.dataset.tema="claro";d.style.colorScheme="light";}try{var f=new URLSearchParams(location.search).get("fonte");if(f==="a"||f==="b")d.dataset.fonte=f;}catch(e){}})();';
