import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHAVE_TEMA, SCRIPT_TEMA_INICIAL, gravarTema, lerTema, temaInicial } from "./tema";

describe("temaInicial", () => {
  it("usa o tema do aparelho quando não há valor salvo", () => {
    expect(temaInicial(true, null)).toBe("escuro");
    expect(temaInicial(false, null)).toBe("claro");
  });

  it("prioriza a escolha salva do usuário sobre o aparelho", () => {
    expect(temaInicial(true, "claro")).toBe("claro");
    expect(temaInicial(false, "escuro")).toBe("escuro");
  });
});

describe("lerTema e gravarTema", () => {
  let store: Map<string, string>;

  beforeEach(() => {
    store = new Map<string, string>();
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (chave: string) => store.get(chave) ?? null,
        setItem: (chave: string, valor: string) => {
          store.set(chave, valor);
        },
        removeItem: (chave: string) => {
          store.delete(chave);
        },
        clear: () => {
          store.clear();
        },
      },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("retorna null quando nada foi salvo ou o valor é inválido", () => {
    expect(lerTema()).toBeNull();
    store.set(CHAVE_TEMA, "azul");
    expect(lerTema()).toBeNull();
  });

  it("grava apenas a chave 'tema' e lê o valor salvo", () => {
    gravarTema("escuro");
    expect([...store.entries()]).toEqual([["tema", "escuro"]]);
    expect(lerTema()).toBe("escuro");

    gravarTema("claro");
    expect([...store.entries()]).toEqual([["tema", "claro"]]);
    expect(lerTema()).toBe("claro");
  });

  it("não lança erro quando localStorage está indisponível", () => {
    vi.stubGlobal("window", {
      localStorage: {
        getItem: () => {
          throw new Error("bloqueado");
        },
        setItem: () => {
          throw new Error("bloqueado");
        },
      },
    });

    expect(lerTema()).toBeNull();
    expect(() => gravarTema("escuro")).not.toThrow();
  });
});

describe("SCRIPT_TEMA_INICIAL", () => {
  it("segue o aparelho quando o localStorage está bloqueado", () => {
    const html = { dataset: {} as Record<string, string>, style: {} as Record<string, string> };
    vi.stubGlobal("document", { documentElement: html });
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new Error("bloqueado");
      },
    });
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("dark") }));
    vi.stubGlobal("location", { search: "?fonte=b" });
    new Function(SCRIPT_TEMA_INICIAL)();
    expect(html.dataset.tema).toBe("escuro");
    expect(html.dataset.fonte).toBeUndefined();
    expect(html.style.colorScheme).toBe("dark");
    vi.unstubAllGlobals();
  });
});
