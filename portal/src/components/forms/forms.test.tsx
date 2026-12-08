import type { Context, ReactElement, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErroPublico, publico, type SeguradoraPublica } from "../../lib/publico";

type HookState =
  | { kind: "state"; value: unknown }
  | { kind: "ref"; current: unknown }
  | { kind: "callback"; fn: unknown; deps: readonly unknown[] | undefined }
  | { kind: "effect"; deps: readonly unknown[] | undefined; cleanup?: () => void };

type PendingEffect = { hook: Extract<HookState, { kind: "effect" }>; fn: () => void | (() => void) };

type MountedNode =
  | { kind: "text"; text: string }
  | { kind: "host"; type: string; key: string | null; props: Record<string, unknown>; children: MountedNode[]; domValue: string }
  | { kind: "comp"; type: (props: Record<string, unknown>) => ReactNode; key: string | null; hooks: HookState[]; children: MountedNode[] }
  | { kind: "group"; type: unknown; key: string | null; children: MountedNode[] };

const runtime = {
  currentComp: null as Extract<MountedNode, { kind: "comp" }> | null,
  hookIndex: 0,
  contexts: new Map<unknown, unknown[]>(),
  pendingEffects: [] as PendingEffect[],
  rerender: () => {},
};

function depsIguais(a: readonly unknown[] | undefined, b: readonly unknown[] | undefined) {
  if (!a || !b || a.length !== b.length) return false;
  return a.every((v, i) => Object.is(v, b[i]));
}

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  return {
    ...actual,
    useState: <T,>(initial: T | (() => T)) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      if (!comp.hooks[idx]) {
        const value = typeof initial === "function" ? (initial as () => T)() : initial;
        comp.hooks[idx] = { kind: "state", value };
      }
      const slot = comp.hooks[idx] as Extract<HookState, { kind: "state" }>;
      const setState = (next: T | ((prev: T) => T)) => {
        const valor = typeof next === "function" ? (next as (prev: T) => T)(slot.value as T) : next;
        if (!Object.is(slot.value, valor)) {
          slot.value = valor;
          runtime.rerender();
        }
      };
      return [slot.value as T, setState] as const;
    },
    useRef: <T,>(initial: T) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      if (!comp.hooks[idx]) comp.hooks[idx] = { kind: "ref", current: initial };
      return comp.hooks[idx] as { current: T };
    },
    useCallback: <T,>(fn: T, deps: readonly unknown[]) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      const prev = comp.hooks[idx] as Extract<HookState, { kind: "callback" }> | undefined;
      if (!prev || !depsIguais(prev.deps, deps)) {
        comp.hooks[idx] = { kind: "callback", fn, deps };
      }
      return (comp.hooks[idx] as Extract<HookState, { kind: "callback" }>).fn as T;
    },
    useEffect: (fn: () => void | (() => void), deps?: readonly unknown[]) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      const prev = comp.hooks[idx] as Extract<HookState, { kind: "effect" }> | undefined;
      if (!prev) {
        const hook: Extract<HookState, { kind: "effect" }> = { kind: "effect", deps };
        comp.hooks[idx] = hook;
        runtime.pendingEffects.push({ hook, fn });
      } else if (!deps || !depsIguais(prev.deps, deps)) {
        prev.deps = deps;
        runtime.pendingEffects.push({ hook: prev, fn });
      }
    },
    useContext: <T,>(ctx: Context<T>) => {
      const stack = runtime.contexts.get(ctx);
      if (stack && stack.length) return stack[stack.length - 1] as T;
      return (ctx as unknown as { _currentValue: T })._currentValue;
    },
  };
});

vi.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }: Record<string, unknown>) => <button {...props}>{children as ReactNode}</button>,
}));
vi.mock("@/components/ui/input", () => ({
  Input: (props: Record<string, unknown>) => <input {...props} />,
}));
vi.mock("@/components/ui/label", () => ({
  Label: ({ children, ...props }: Record<string, unknown>) => <label {...props}>{children as ReactNode}</label>,
}));
vi.mock("@/components/forms/turnstile", async () => {
  const { useEffect, useRef } = await import("react");
  return {
    Turnstile: ({ action, onToken }: { action?: string; onToken?: (token: string | null) => void }) => {
      const emitido = useRef(false);
      useEffect(() => {
        if (emitido.current) return;
        emitido.current = true;
        onToken?.(`tok-${action ?? "padrao"}`);
      }, [action, onToken]);
      return null;
    },
  };
});
vi.mock("@/components/forms/cadastro-form", async () => import("./cadastro-form"));
vi.mock("@/components/forms/envio-documentos", async () => import("./envio-documentos"));
vi.mock("@/lib/cadastro", async () => import("../../lib/cadastro"));
vi.mock("@/lib/documentos", async () => import("../../lib/documentos"));
vi.mock("@/lib/publico", async () => import("../../lib/publico"));
vi.mock("@/lib/utils", async () => import("../../lib/utils"));

vi.mock("next/link", () => ({
  default: ({ children, ...props }: Record<string, unknown>) => <a {...props}>{children as ReactNode}</a>,
}));

vi.mock("lucide-react", () => ({
  Check: () => null,
}));

const { CompletarForm, ehTokenInvalido } = await import("./completar-form");
const { CadastroForm, VOLTE_EM_INSTANTES } = await import("./cadastro-form");
const { EnvioDocumentos } = await import("./envio-documentos");

function toArray(node: ReactNode): (ReactElement | string | number)[] {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (Array.isArray(node)) return node.flatMap(toArray);
  if (typeof node === "string" || typeof node === "number") return [node];
  return [node as ReactElement];
}

function desmontar(node: MountedNode) {
  if (node.kind === "text") return;
  for (const child of node.children) desmontar(child);
  if (node.kind === "comp") {
    for (const h of node.hooks) {
      if (h.kind === "effect" && h.cleanup) {
        h.cleanup();
        h.cleanup = undefined;
      }
    }
  }
}

function reconciliarLista(prevList: MountedNode[], nextRaw: ReactNode): MountedNode[] {
  const nextList = toArray(nextRaw);
  const usados = new Set<number>();
  const porChave = new Map<string, { idx: number; node: MountedNode }>();
  prevList.forEach((n, idx) => {
    if (n.kind !== "text" && n.key !== null) porChave.set(n.key, { idx, node: n });
  });

  const resultado = nextList.map((el, idx): MountedNode => {
    if (typeof el === "string" || typeof el === "number") {
      return { kind: "text", text: String(el) };
    }
    const key = el.key ?? null;
    let prev: MountedNode | undefined;
    if (key !== null) {
      const achado = porChave.get(key);
      if (achado && achado.node.kind !== "text" && achado.node.type === el.type) {
        usados.add(achado.idx);
        prev = achado.node;
      }
    } else {
      const candidato = prevList[idx];
      if (candidato && candidato.kind !== "text" && candidato.key === null && candidato.type === el.type && !usados.has(idx)) {
        usados.add(idx);
        prev = candidato;
      }
    }
    return reconciliarElemento(prev, el);
  });

  prevList.forEach((n, idx) => {
    if (!usados.has(idx)) desmontar(n);
  });
  return resultado;
}

function reconciliarElemento(prev: MountedNode | undefined, el: ReactElement): MountedNode {
  const type = el.type;
  const key = el.key ?? null;
  const props = (el.props ?? {}) as Record<string, unknown>;

  if (typeof type === "string") {
    const reuse = prev?.kind === "host" && prev.type === type && prev.key === key ? prev : undefined;
    const node: Extract<MountedNode, { kind: "host" }> = reuse ?? {
      kind: "host",
      type,
      key,
      props,
      children: [],
      domValue: typeof props.defaultValue === "string" ? props.defaultValue : "",
    };
    node.props = props;
    node.children = reconciliarLista(node.children, props.children as ReactNode);
    return node;
  }

  if (typeof type === "function") {
    const fn = type as (p: Record<string, unknown>) => ReactNode;
    const reuse = prev?.kind === "comp" && prev.type === fn && prev.key === key ? prev : undefined;
    const node: Extract<MountedNode, { kind: "comp" }> = reuse ?? { kind: "comp", type: fn, key, hooks: [], children: [] };
    const anterior = runtime.currentComp;
    const anteriorIdx = runtime.hookIndex;
    runtime.currentComp = node;
    runtime.hookIndex = 0;
    let rendered: ReactNode;
    try {
      rendered = fn(props);
    } finally {
      runtime.currentComp = anterior;
      runtime.hookIndex = anteriorIdx;
    }
    node.children = reconciliarLista(node.children, rendered);
    return node;
  }

  // Fragment ou Context.Provider
  const maybeProvider = type as { _context?: unknown; Provider?: unknown };
  const ctxKey = maybeProvider._context ?? (maybeProvider.Provider ? type : null);
  const prevChildren = prev && prev.kind === "group" ? prev.children : [];
  let children: MountedNode[];
  if (ctxKey && "value" in props) {
    const stack = runtime.contexts.get(ctxKey) ?? [];
    stack.push(props.value);
    runtime.contexts.set(ctxKey, stack);
    try {
      children = reconciliarLista(prevChildren, props.children as ReactNode);
    } finally {
      stack.pop();
    }
  } else {
    children = reconciliarLista(prevChildren, props.children as ReactNode);
  }
  return { kind: "group", type, key, children };
}

function montar(el: ReactElement) {
  let raiz: MountedNode[] = [];
  let renderizando = false;
  let pendente = false;

  function render() {
    if (renderizando) { pendente = true; return; }
    renderizando = true;
    try {
      do {
        pendente = false;
        raiz = reconciliarLista(raiz, el);
        const efeitos = runtime.pendingEffects.splice(0);
        for (const ef of efeitos) {
          ef.hook.cleanup?.();
          ef.hook.cleanup = ef.fn() || undefined;
        }
      } while (pendente);
    } finally {
      renderizando = false;
    }
  }

  runtime.rerender = render;
  render();

  const texto = (nodes: MountedNode[] = raiz): string =>
    nodes.map(n => (n.kind === "text" ? n.text : texto(n.children))).join("");

  const buscarTodos = (pred: (n: Extract<MountedNode, { kind: "host" }>) => boolean, nodes: MountedNode[] = raiz): Extract<MountedNode, { kind: "host" }>[] => {
    const acc: Extract<MountedNode, { kind: "host" }>[] = [];
    for (const n of nodes) {
      if (n.kind === "host" && pred(n)) acc.push(n);
      if (n.kind !== "text") acc.push(...buscarTodos(pred, n.children));
    }
    return acc;
  };

  return {
    texto: () => texto(),
    buscarTodos,
    desmontar: () => { for (const n of raiz) desmontar(n); },
  };
}

const flush = () => new Promise<void>(resolve => setTimeout(resolve, 0));

const catalogoFicticio: SeguradoraPublica[] = [
  { seguradora: "excelsior", nome: "Excelsior", versao: 1, requisitos: { campos: ["email"] } },
];

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("CompletarForm — falha de rede/503 permite tentar de novo", () => {
  function stubBrowser(hash: string) {
    const loc = { hash, pathname: "/cadastro/completar", origin: "https://portal.exemplo" };
    const replaceState = vi.fn((_s: unknown, _t: string, url: string) => {
      loc.hash = "";
      loc.pathname = url;
    });
    vi.stubGlobal("window", { location: loc, addEventListener: vi.fn(), removeEventListener: vi.fn() });
    vi.stubGlobal("history", { replaceState });
    return { loc, replaceState };
  }

  it("classifica só 422 no campo token como link inválido", () => {
    expect(ehTokenInvalido(new ErroPublico(422, "token"))).toBe(true);
    expect(ehTokenInvalido(new ErroPublico(422, "seguradoras"))).toBe(false);
    expect(ehTokenInvalido(new ErroPublico(422, null))).toBe(false);
    expect(ehTokenInvalido(new ErroPublico(503))).toBe(false);
    expect(ehTokenInvalido(new ErroPublico(0))).toBe(false);
  });

  it("em falha de rede (0) mostra volte em instantes e botão tentar de novo que repete as leituras", async () => {
    const { replaceState } = stubBrowser("#tok-ficticio-rede");
    const lerCompletar = vi.spyOn(publico, "lerCompletar")
      .mockRejectedValueOnce(new ErroPublico(0))
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [] });
    const requisitos = vi.spyOn(publico, "requisitos")
      .mockResolvedValueOnce(catalogoFicticio)
      .mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(replaceState).toHaveBeenCalledWith(null, "", "/cadastro/completar");
    expect(tela.texto()).toContain(VOLTE_EM_INSTANTES);
    const botoes = tela.buscarTodos(n => n.type === "button" && n.children.some(c => c.kind === "text" && /tentar de novo/i.test(c.text)));
    expect(botoes).toHaveLength(1);

    (botoes[0].props.onClick as () => void)();
    await flush();

    expect(lerCompletar).toHaveBeenCalledTimes(2);
    expect(lerCompletar).toHaveBeenNthCalledWith(2, "tok-ficticio-rede");
    expect(requisitos).toHaveBeenCalledTimes(2);
    expect(tela.texto()).toContain("Seguradoras a adicionar");
    expect(tela.texto()).toContain("Excelsior");
    tela.desmontar();
  });

  it("em 503 mostra volte em instantes com tentar de novo e repete ambas as leituras", async () => {
    stubBrowser("#tok-ficticio-503");
    const lerCompletar = vi.spyOn(publico, "lerCompletar")
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [] })
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [] });
    const requisitos = vi.spyOn(publico, "requisitos")
      .mockRejectedValueOnce(new ErroPublico(503))
      .mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(tela.texto()).toContain(VOLTE_EM_INSTANTES);
    const botao = tela.buscarTodos(n => n.type === "button")[0];
    expect(botao).toBeDefined();
    (botao.props.onClick as () => void)();
    await flush();

    expect(lerCompletar).toHaveBeenCalledTimes(2);
    expect(requisitos).toHaveBeenCalledTimes(2);
    expect(tela.texto()).toContain("Link válido até");
    tela.desmontar();
  });

  it("só 422 no campo token marca link inválido (terminal, sem tentar de novo)", async () => {
    stubBrowser("#tok-expirado");
    vi.spyOn(publico, "lerCompletar").mockRejectedValueOnce(new ErroPublico(422, "token"));
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(tela.texto()).toContain("Este link não vale mais");
    expect(tela.buscarTodos(n => n.type === "button")).toHaveLength(0);
    tela.desmontar();
  });

  it("422 em outro campo não marca link como inválido e oferece tentar de novo", async () => {
    stubBrowser("#tok-outro-422");
    vi.spyOn(publico, "lerCompletar").mockRejectedValueOnce(new ErroPublico(422, "outro"));
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(tela.texto()).toContain(VOLTE_EM_INSTANTES);
    expect(tela.texto()).not.toContain("Este link não vale mais");
    expect(tela.buscarTodos(n => n.type === "button")).toHaveLength(1);
    tela.desmontar();
  });
});

describe("CadastroForm — endereço por CEP, fallback manual e comprovante bancário obrigatório", () => {
  function stubWindow() {
    vi.stubGlobal("window", {
      location: { hash: "", pathname: "/cadastro", origin: "https://portal.exemplo" },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
  }

  it("começa sem campos manuais de endereço (só CEP) e sempre lista comprovante bancário com texto de ajuda", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")).toHaveLength(1);
    for (const nome of ["logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome)).toHaveLength(0);
    }
    expect(tela.texto()).toContain("Comprovante de dados bancários");
    expect(tela.texto()).toContain("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.");

    tela.desmontar();
  });

  it("preenche rua, bairro, cidade e UF via GET /publico/cep/{cep} e libera número e complemento", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const consultarCep = vi.spyOn(publico, "cep").mockResolvedValueOnce({
      cep: "29050000",
      logradouro: "Rua Ficticia das Flores",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
    });

    const tela = montar(<CadastroForm />);
    await flush();

    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")[0];
    (campoCep.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "29050-000" } });
    await flush();

    expect(consultarCep).toHaveBeenCalledWith("29050000");
    expect(tela.texto()).toContain("Rua Ficticia das Flores");
    expect(tela.texto()).toContain("Centro");
    expect(tela.texto()).toContain("Vitoria/ES");

    // Campos do CEP ficam como hidden (somente leitura) e número/complemento editáveis
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "bairro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "numero" && n.props.type !== "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("em falha de CEP (404/503/429) libera a digitação manual dos campos de endereço", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cep").mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();

    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")[0];
    (campoCep.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "29099999" } });
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    for (const nome of ["cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(1);
    }

    tela.desmontar();
  });
});

describe("EnvioDocumentos — sempre pede comprovante_bancario", () => {
  it("mesmo com lista vazia da seguradora, renderiza upload de comprovante_bancario com texto de ajuda", () => {
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={[]} />);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.id === "doc-comprovante_bancario")).toHaveLength(1);
    expect(tela.texto()).toContain("Comprovante de dados bancários");
    expect(tela.texto()).toContain("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.");
    tela.desmontar();
  });
});

describe("CadastroForm — campos de PIX e conta têm keys distintas", () => {
  it("ao trocar de PIX para conta, nenhum valor digitado em PIX fica em campo de conta", async () => {
    vi.stubGlobal("window", {
      location: { hash: "", pathname: "/cadastro", origin: "https://portal.exemplo" },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    const radioPagamento = (valor: "conta" | "pix") =>
      tela.buscarTodos(n => n.type === "input" && n.props.name === "pagamento" && n.props.value === valor)[0];

    const chavesDoBloco = (chaveBloco: string) => {
      const bloco = tela.buscarTodos(n => n.type === "div" && n.key === chaveBloco)[0];
      expect(bloco).toBeDefined();
      return bloco.children.map(c => (c.kind !== "text" ? c.key : null));
    };

    // Troca para PIX e digita uma chave no input não-controlado
    (radioPagamento("pix").props.onChange as () => void)();
    expect(chavesDoBloco("pagamento-pix")).toEqual(["pix_tipo", "pix_chave"]);
    const inputPix = tela.buscarTodos(n => n.type === "input" && n.props.name === "pix_chave")[0];
    expect(inputPix).toBeDefined();
    inputPix.domValue = "pix@corretora.exemplo";

    const selectPix = tela.buscarTodos(n => n.type === "select" && n.props.name === "pix_tipo")[0];
    expect(selectPix).toBeDefined();
    selectPix.domValue = "email";

    // Troca de PIX para conta bancária: nenhum input pode herdar a chave PIX
    (radioPagamento("conta").props.onChange as () => void)();
    expect(chavesDoBloco("pagamento-conta")).toEqual(["banco_codigo", "agencia", "conta", "digito"]);
    const camposConta = ["banco_codigo", "agencia", "conta", "digito"].map(nome =>
      tela.buscarTodos(n => n.type === "input" && n.props.name === nome)[0],
    );
    for (const campo of camposConta) {
      expect(campo).toBeDefined();
      expect(campo).not.toBe(inputPix);
      expect(campo.domValue).toBe("");
    }

    // E ao voltar para PIX, nenhum valor digitado em conta vaza para chave PIX
    camposConta[1].domValue = "1234";
    (radioPagamento("pix").props.onChange as () => void)();
    const inputPixNovo = tela.buscarTodos(n => n.type === "input" && n.props.name === "pix_chave")[0];
    expect(inputPixNovo).not.toBe(camposConta[1]);
    expect(inputPixNovo.domValue).toBe("");

    tela.desmontar();
  });
});

describe("CadastroForm — endereço por CEP, fallback manual e comprovante bancário obrigatório", () => {
  function stubWindow() {
    vi.stubGlobal("window", {
      location: { hash: "", pathname: "/cadastro", origin: "https://portal.exemplo" },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
  }

  it("começa sem campos manuais de endereço (só CEP) e sempre lista comprovante bancário com texto de ajuda", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")).toHaveLength(1);
    for (const nome of ["logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome)).toHaveLength(0);
    }
    expect(tela.texto()).toContain("Comprovante de dados bancários");
    expect(tela.texto()).toContain("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.");

    tela.desmontar();
  });

  it("preenche rua, bairro, cidade e UF via GET /publico/cep/{cep} e libera número e complemento", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const consultarCep = vi.spyOn(publico, "cep").mockResolvedValueOnce({
      cep: "29050000",
      logradouro: "Rua Ficticia das Flores",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
    });

    const tela = montar(<CadastroForm />);
    await flush();

    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")[0];
    (campoCep.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "29050-000" } });
    await flush();

    expect(consultarCep).toHaveBeenCalledWith("29050000");
    expect(tela.texto()).toContain("Rua Ficticia das Flores");
    expect(tela.texto()).toContain("Centro");
    expect(tela.texto()).toContain("Vitoria/ES");

    // Campos do CEP ficam como hidden (somente leitura) e número/complemento editáveis
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "bairro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "numero" && n.props.type !== "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("refazer a busca do CEP mantém número e complemento digitados e atualiza rua, bairro, cidade e UF", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cep")
      .mockResolvedValueOnce({ cep: "29050000", logradouro: "Rua Ficticia A", bairro: "Centro", cidade: "Vitoria", uf: "ES" })
      .mockResolvedValueOnce({ cep: "29100000", logradouro: "Rua Ficticia B", bairro: "Praia", cidade: "Vila Velha", uf: "ES" });

    const tela = montar(<CadastroForm />);
    await flush();
    const digitar = (nome: string, valor: string) => {
      const campo = tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")[0];
      campo.domValue = valor;
      (campo.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: valor } });
    };

    digitar("cep", "29050-000");
    await flush();
    digitar("numero", "123");
    digitar("complemento", "Sala 4");
    digitar("cep", "29100-00");
    await flush();
    digitar("cep", "29100-000");
    await flush();

    expect(tela.texto()).toContain("Rua Ficticia B");
    expect(tela.texto()).toContain("Vila Velha/ES");
    const hidden = (nome: string) => tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type === "hidden")[0]?.props.value;
    expect(hidden("logradouro")).toBe("Rua Ficticia B");
    expect(hidden("bairro")).toBe("Praia");
    // os inputs foram remontados: o valor enviado é o que voltou como defaultValue
    for (const [nome, valor] of [["numero", "123"], ["complemento", "Sala 4"]]) {
      const campo = tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden");
      expect(campo).toHaveLength(1);
      expect(campo[0].domValue).toBe(valor);
    }

    tela.desmontar();
  });

  it("em falha de CEP (404/503/429) libera a digitação manual dos campos de endereço", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cep").mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();

    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")[0];
    (campoCep.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "29099999" } });
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    for (const nome of ["cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(1);
    }

    tela.desmontar();
  });
});

describe("EnvioDocumentos — sempre pede comprovante_bancario", () => {
  it("mesmo com lista vazia da seguradora, renderiza upload de comprovante_bancario com texto de ajuda", () => {
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={[]} />);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.id === "doc-comprovante_bancario")).toHaveLength(1);
    expect(tela.texto()).toContain("Comprovante de dados bancários");
    expect(tela.texto()).toContain("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.");
    tela.desmontar();
  });
});

describe("CadastroForm — endereço da Receita completo, parcial e 422 em campo de endereço", () => {
  const CNPJ_FICTICIO = "11.222.333/0001-81";

  function stubWindow() {
    vi.stubGlobal("window", {
      location: { hash: "", pathname: "/cadastro", origin: "https://portal.exemplo" },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      cb(0);
      return 0;
    });
    vi.stubGlobal("HTMLInputElement", class {});
  }

  async function consultarCnpj(tela: ReturnType<typeof montar>, cnpj = CNPJ_FICTICIO) {
    const campoCnpj = tela.buscarTodos(n => n.type === "input" && n.props.name === "cnpj")[0];
    (campoCnpj.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: cnpj } });
    const botaoBuscar = tela.buscarTodos(
      n => n.type === "button" && n.children.some(c => c.kind === "text" && c.text === "Buscar dados do CNPJ"),
    )[0];
    expect(botaoBuscar).toBeDefined();
    (botaoBuscar.props.onClick as () => void)();
    await flush();
  }

  it("Receita completa (CEP, logradouro, bairro, cidade e UF): exibe só leitura e deixa só campos vazios editáveis", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Ficticia Ltda",
      endereco: {
        cep: "29050000",
        logradouro: "Rua Exemplo",
        numero: "100",
        complemento: null,
        bairro: "Centro",
        municipio: "Vitoria",
        uf: "ES",
      },
      susep: "ausente",
      susep_codigo: null,
      susep_situacao: null,
    });

    const tela = montar(<CadastroForm />);
    await flush();
    await consultarCnpj(tela);

    expect(tela.texto()).toContain("Endereço da Receita");
    expect(tela.texto()).toContain("Rua Exemplo, 100");
    expect(tela.texto()).toContain("Centro · Vitoria/ES · CEP 29050-000");

    for (const nome of ["cep", "logradouro", "numero", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type === "hidden")).toHaveLength(1);
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(0);
    }
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("Receita parcial: mostra fluxo de CEP pré-preenchendo o que veio da Receita e completa pelo CEP", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Parcial Ltda",
      endereco: {
        cep: "29050000",
        logradouro: null,
        numero: "100",
        complemento: null,
        bairro: null,
        municipio: "Vitoria",
        uf: "ES",
      },
      susep: "ausente",
      susep_codigo: null,
      susep_situacao: null,
    });
    const consultarCep = vi.spyOn(publico, "cep").mockResolvedValueOnce({
      cep: "29050000",
      logradouro: "Avenida Exemplo Ficticia",
      bairro: "Praia Ficticia",
      cidade: "Vitoria",
      uf: "ES",
    });

    const tela = montar(<CadastroForm />);
    await flush();
    await consultarCnpj(tela);

    // Mostra o fluxo de CEP com CEP e dados parciais da Receita pré-preenchidos
    expect(tela.texto()).toContain("Endereço parcial da Receita");
    expect(tela.texto()).toContain("Vitoria/ES");
    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep" && n.props.type !== "hidden")[0];
    expect(campoCep).toBeDefined();
    expect(campoCep.props.value).toBe("29050-000");
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "numero" && n.props.type === "hidden")).toHaveLength(1);

    // Buscar CEP completa logradouro e bairro e mantém número vindo da Receita
    const botaoCep = tela.buscarTodos(
      n => n.type === "button" && n.children.some(c => c.kind === "text" && c.text === "Buscar CEP"),
    )[0];
    (botaoCep.props.onClick as () => void)();
    await flush();

    expect(consultarCep).toHaveBeenCalledWith("29050000");
    expect(tela.texto()).toContain("Endereço pelo CEP");
    expect(tela.texto()).toContain("Avenida Exemplo Ficticia, 100");
    expect(tela.texto()).toContain("Praia Ficticia · Vitoria/ES");
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "bairro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "numero" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("trocar o CNPJ descarta número e complemento digitados para a corretora anterior", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const semNumero = {
      receita: "ok" as const,
      razao_social: "Corretora Parcial Ltda",
      endereco: { cep: "29050000", logradouro: null, numero: null, complemento: null, bairro: null, municipio: "Vitoria", uf: "ES" },
      susep: "ausente" as const,
      susep_codigo: null,
      susep_situacao: null,
    };
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce(semNumero).mockResolvedValueOnce(semNumero);
    vi.spyOn(publico, "cep").mockResolvedValue({ cep: "29050000", logradouro: "Rua Ficticia A", bairro: "Centro", cidade: "Vitoria", uf: "ES" });
    const buscarCep = async () => {
      const botao = tela.buscarTodos(n => n.type === "button" && n.children.some(c => c.kind === "text" && c.text === "Buscar CEP"))[0];
      expect(botao).toBeDefined();
      (botao.props.onClick as () => void)();
      await flush();
    };

    const tela = montar(<CadastroForm />);
    await flush();
    await consultarCnpj(tela);
    await buscarCep();
    const campo = (nome: string) => tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden");
    for (const [nome, valor] of [["numero", "77"], ["complemento", "Sala 9"]]) {
      const c = campo(nome)[0];
      expect(c).toBeDefined();
      c.domValue = valor;
      (c.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: valor } });
    }

    await consultarCnpj(tela, "11.444.777/0001-61");
    await buscarCep();

    for (const nome of ["numero", "complemento"]) {
      expect(campo(nome)).toHaveLength(1);
      expect(campo(nome)[0].domValue ?? "").toBe("");
    }

    tela.desmontar();
  });

  it("Receita parcial + falha de CEP: libera edição manual só dos campos vazios", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Parcial Ltda",
      endereco: {
        cep: null,
        logradouro: null,
        numero: null,
        complemento: null,
        bairro: null,
        municipio: "Vitoria",
        uf: "ES",
      },
      susep: "ausente",
      susep_codigo: null,
      susep_situacao: null,
    });
    vi.spyOn(publico, "cep").mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();
    await consultarCnpj(tela);

    const campoCep = tela.buscarTodos(n => n.type === "input" && n.props.name === "cep")[0];
    (campoCep.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "29099999" } });
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    // Campos trazidos pela Receita seguem só leitura (hidden)
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "cidade" && n.props.type !== "hidden")).toHaveLength(0);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "uf" && n.props.type !== "hidden")).toHaveLength(0);
    // Campos vazios ficam editáveis
    for (const nome of ["logradouro", "numero", "complemento", "bairro"]) {
      expect(tela.buscarTodos(n => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(1);
    }

    tela.desmontar();
  });

  it("422 campo_invalido em logradouro libera a edição do campo mesmo com endereço da Receita", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Ficticia Ltda",
      endereco: {
        cep: "29050000",
        logradouro: "Rua Exemplo",
        numero: "100",
        complemento: null,
        bairro: "Centro",
        municipio: "Vitoria",
        uf: "ES",
      },
      susep: "ausente",
      susep_codigo: null,
      susep_situacao: null,
    });
    vi.spyOn(publico, "criarPedido").mockRejectedValueOnce(new ErroPublico(422, "logradouro"));
    const FormDataOriginal = FormData;
    vi.stubGlobal("FormData", class extends FormDataOriginal {
      constructor(root?: HTMLFormElement) {
        super();
        if (root) {
          this.append("razao_social", "Corretora Ficticia Ltda");
          this.append("email", "cadastro@exemplo.com");
          this.append("cep", "29050000");
          this.append("logradouro", "Rua Exemplo");
          this.append("numero", "100");
          this.append("bairro", "Centro");
          this.append("cidade", "Vitoria");
          this.append("uf", "ES");
          this.append("pagamento", "conta");
          this.append("banco_codigo", "341");
          this.append("agencia", "1234");
          this.append("conta", "56789");
          this.append("digito", "0");
        }
      }
    });

    const tela = montar(<CadastroForm />);
    await flush();
    await consultarCnpj(tela);

    // Antes do 422, logradouro está oculto (só leitura)
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type !== "hidden")).toHaveLength(0);

    // Marca a seguradora e envia o formulário
    const checkboxSeguradora = tela.buscarTodos(n => n.type === "input" && n.props.type === "checkbox" && !n.props.name)[0];
    (checkboxSeguradora.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });

    const formEl = tela.buscarTodos(n => n.type === "form")[0];
    const fakeForm = { querySelectorAll: () => [] } as unknown as HTMLFormElement;
    await (formEl.props.onSubmit as (e: { preventDefault: () => void; currentTarget: HTMLFormElement }) => Promise<void>)({
      preventDefault: vi.fn(),
      currentTarget: fakeForm,
    });
    await flush();

    // Após o 422 em logradouro, o campo vira editável com o valor anterior e mensagem de erro
    expect(tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(0);
    const inputLogradouro = tela.buscarTodos(n => n.type === "input" && n.props.name === "logradouro" && n.props.type !== "hidden");
    expect(inputLogradouro).toHaveLength(1);
    expect(inputLogradouro[0].props.defaultValue).toBe("Rua Exemplo");
    expect(inputLogradouro[0].props["aria-invalid"]).toBe(true);
    expect(tela.texto()).toContain("Confira este campo.");

    tela.desmontar();
  });
});
