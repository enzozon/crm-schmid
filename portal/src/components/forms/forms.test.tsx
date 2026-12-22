import type { Context, ReactElement, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErroPublico, publico, type SeguradoraPublica } from "../../lib/publico";
import * as documentosLib from "../../lib/documentos";
import { AVISO_RASCUNHO_PARAGRAFOS, AVISO_RASCUNHO_TITULO, rascunho, type RascunhoLido } from "../../lib/cadastro";

type HookState =
  | { kind: "state"; value: unknown }
  | { kind: "ref"; current: unknown }
  | { kind: "memo"; value: unknown; deps: readonly unknown[] | undefined }
  | { kind: "callback"; fn: unknown; deps: readonly unknown[] | undefined }
  | { kind: "effect"; deps: readonly unknown[] | undefined; cleanup?: () => void }
  | { kind: "sync"; subscribe: (cb: () => void) => () => void; cleanup?: () => void };

type PendingEffect = { hook: Extract<HookState, { kind: "effect" }>; fn: () => void | (() => void) };

type FakeHostDom = {
  focus: ReturnType<typeof vi.fn>;
  textContent: string;
};

type MountedNode =
  | { kind: "text"; text: string }
  | {
      kind: "host";
      type: string;
      key: string | null;
      props: Record<string, unknown>;
      children: MountedNode[];
      domValue: string;
      dom: FakeHostDom;
    }
  | {
      kind: "comp";
      type: (props: Record<string, unknown>) => ReactNode;
      key: string | null;
      hooks: HookState[];
      children: MountedNode[];
    }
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
    useMemo: <T,>(fn: () => T, deps: readonly unknown[]) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      const prev = comp.hooks[idx] as Extract<HookState, { kind: "memo" }> | undefined;
      if (!prev || !depsIguais(prev.deps, deps)) {
        comp.hooks[idx] = { kind: "memo", value: fn(), deps };
      }
      return (comp.hooks[idx] as Extract<HookState, { kind: "memo" }>).value as T;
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
    useSyncExternalStore: <T,>(
      subscribe: (cb: () => void) => () => void,
      getSnapshot: () => T,
    ) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      if (!comp.hooks[idx]) {
        const hook: Extract<HookState, { kind: "sync" }> = { kind: "sync", subscribe };
        hook.cleanup = subscribe(() => runtime.rerender());
        comp.hooks[idx] = hook;
      }
      return getSnapshot();
    },
    useContext: <T,>(ctx: Context<T>) => {
      const stack = runtime.contexts.get(ctx);
      if (stack && stack.length) return stack[stack.length - 1] as T;
      return (ctx as unknown as { _currentValue: T })._currentValue;
    },
  };
});

vi.mock("motion/react", () => {
  const tags = {
    div: ({ children, ...props }: Record<string, unknown>) => <div {...props}>{children as ReactNode}</div>,
  };
  return {
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
    LazyMotion: ({ children }: { children?: ReactNode }) => <>{children}</>,
    domAnimation: {},
    motion: tags,
    m: tags,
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
vi.mock("@/components/ui/textarea", () => ({
  Textarea: (props: Record<string, unknown>) => <textarea {...props} />,
}));
vi.mock("@/components/fx/border-beam", async () => import("../fx/border-beam"));
vi.mock("@/components/fx/usar-movimento", async () => import("../fx/usar-movimento"));
vi.mock("@/data/partners", async () => import("../../data/partners"));
vi.mock("@/data/seguradoras-ramos", async () => import("../../data/seguradoras-ramos"));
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

vi.mock("lucide-react", () => {
  const Icon = () => null;
  return {
    ArrowLeft: Icon,
    Trash2: Icon,
    Plus: Icon,
    ArrowRight: Icon,
    Building2: Icon,
    Check: Icon,
    Clock: Icon,
    Copy: Icon,
    FileCheck2: Icon,
    FileText: Icon,
    FileUp: Icon,
    Loader2: Icon,
    Mail: Icon,
    MapPin: Icon,
    Search: Icon,
    Send: Icon,
    ShieldCheck: Icon,
  };
});

const { CompletarForm, ehTokenInvalido } = await import("./completar-form");
const { CadastroForm, LINK_EXPIRADO, VOLTE_EM_INSTANTES } = await import("./cadastro-form");
const { EnvioDocumentos } = await import("./envio-documentos");

function toArray(node: ReactNode): (ReactElement | string | number)[] {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (Array.isArray(node)) return node.flatMap(toArray);
  if (typeof node === "string" || typeof node === "number") return [node];
  return [node as ReactElement];
}

function extrairTexto(nodes: MountedNode[]): string {
  return nodes.map((n) => (n.kind === "text" ? n.text : extrairTexto(n.children))).join("");
}

function desmontar(node: MountedNode) {
  if (node.kind === "text") return;
  for (const child of node.children) desmontar(child);
  if (node.kind === "comp") {
    for (const h of node.hooks) {
      if ((h.kind === "effect" || h.kind === "sync") && h.cleanup) {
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
      if (
        candidato &&
        candidato.kind !== "text" &&
        candidato.key === null &&
        candidato.type === el.type &&
        !usados.has(idx)
      ) {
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
      dom: { focus: vi.fn(), textContent: "" },
    };
    node.props = props;
    node.children = reconciliarLista(node.children, props.children as ReactNode);
    node.dom.textContent = extrairTexto(node.children);
    const refProp = props.ref;
    if (refProp && typeof refProp === "object" && "current" in refProp) {
      (refProp as { current: unknown }).current = node.dom;
    } else if (typeof refProp === "function") {
      (refProp as (v: unknown) => void)(node.dom);
    }
    return node;
  }

  if (typeof type === "function") {
    const fn = type as (p: Record<string, unknown>) => ReactNode;
    const reuse = prev?.kind === "comp" && prev.type === fn && prev.key === key ? prev : undefined;
    const node: Extract<MountedNode, { kind: "comp" }> = reuse ?? {
      kind: "comp",
      type: fn,
      key,
      hooks: [],
      children: [],
    };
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
    if (renderizando) {
      pendente = true;
      return;
    }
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

  const texto = (nodes: MountedNode[] = raiz): string => extrairTexto(nodes);

  const buscarTodos = (
    pred: (n: Extract<MountedNode, { kind: "host" }>) => boolean,
    nodes: MountedNode[] = raiz,
  ): Extract<MountedNode, { kind: "host" }>[] => {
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
    desmontar: () => {
      for (const n of raiz) desmontar(n);
    },
  };
}

const flush = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

const CNPJ_FICTICIO = "11.222.333/0001-81";

const catalogoFicticio: SeguradoraPublica[] = [
  { seguradora: "excelsior", nome: "Excelsior", versao: 1, requisitos: { campos: ["email"] } },
  { seguradora: "bradesco", nome: "Bradesco", versao: 1, requisitos: { campos: ["telefone"] } },
];

function stubWindow(opcoes: { reduzido?: boolean } = {}) {
  vi.stubGlobal("window", {
    location: { hash: "", pathname: "/cadastro", origin: "https://portal.exemplo" },
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    matchMedia: (query: string) => ({
      matches: Boolean(opcoes.reduzido && query.includes("prefers-reduced-motion")),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  });
  vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
    cb(0);
    return 0;
  });
  // funil (spec 020): nenhum evento sai para a rede nos testes
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
}

function preencherContato(tela: ReturnType<typeof montar>) {
  preencherInput(tela, "contato_nome", "Fulana de Teste");
  preencherInput(tela, "email", "contato@exemplo.com");
  preencherInput(tela, "telefone", "(27) 90000-0000");
}

/** Conclui a etapa 1 recusando o aviso do rascunho ("Continuar sem salvar"). */
async function concluirEtapa1SemSalvar(tela: ReturnType<typeof montar>) {
  preencherContato(tela);
  clicarBotao(tela, /^Continuar$/);
  await flush();
  clicarBotao(tela, "Continuar sem salvar");
  await flush();
}

function clicarBotao(tela: ReturnType<typeof montar>, rotulo: RegExp | string) {
  const botoes = tela.buscarTodos(
    (n) =>
      n.type === "button" &&
      (typeof rotulo === "string" ? n.dom.textContent.trim() === rotulo : rotulo.test(n.dom.textContent)),
  );
  expect(botoes.length).toBeGreaterThan(0);
  (botoes[0].props.onClick as () => void)();
}

function preencherInput(tela: ReturnType<typeof montar>, name: string, value: string) {
  const campo = tela.buscarTodos((n) => n.type === "input" && n.props.name === name && n.props.type !== "hidden")[0];
  expect(campo).toBeDefined();
  (campo.props.onChange as (e: { target: { value: string } }) => void)({ target: { value } });
}

async function irAteEtapaDados(
  tela: ReturnType<typeof montar>,
  opcoes: { consultarCnpj?: boolean; cnpj?: string } = {},
) {
  preencherInput(tela, "cnpj", opcoes.cnpj ?? CNPJ_FICTICIO);
  if (opcoes.consultarCnpj) {
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();
  }
  await concluirEtapa1SemSalvar(tela);
  const cardExcelsior = tela.buscarTodos(
    (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
  )[0];
  expect(cardExcelsior).toBeDefined();
  (cardExcelsior.props.onClick as () => void)();
  clicarBotao(tela, /Continuar/i);
  await flush();
}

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
    vi.stubGlobal("window", {
      location: loc,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      matchMedia: () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
    });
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

  it("spec 026: pedido antigo (faltam_dados) mostra sócios e perguntas; documentos por sócio", async () => {
    stubBrowser("#tok-ficticio-socios");
    vi.spyOn(publico, "lerCompletar").mockResolvedValueOnce({
      expira_em: "2026-12-31",
      documentos: [{ tipo: "socio_rg", max: 4 }, { tipo: "socio_susep", max: 1 }],
      socios: 2,
      faltam_dados: true,
      socios_susep: [2],
    });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(tela.texto()).toContain("Enviar dados dos sócios");
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "socio_0_cpf")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "retem_inss")).toHaveLength(2);
    // RG por sócio; habilitação SUSEP só do sócio 2 (o que tem SUSEP)
    expect(tela.texto()).toContain("RG de Sócio 1");
    expect(tela.texto()).toContain("RG de Sócio 2");
    expect(tela.texto()).toContain("Habilitação SUSEP de Sócio 2");
    expect(tela.texto()).not.toContain("Habilitação SUSEP de Sócio 1");
    tela.desmontar();
  });

  it("spec 039: pedido aberto mostra só as perguntas em aberto, sem reabrir os sócios", async () => {
    stubBrowser("#tok-ficticio-perguntas");
    vi.spyOn(publico, "lerCompletar").mockResolvedValueOnce({
      expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1],
      perguntas: ["producao_zurich", "ranking_seguradoras"],
    });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    const campos = (nome: string) => tela.buscarTodos((n) => n.type === "input" && n.props.name === nome).length;
    expect(tela.texto()).toContain("Enviar respostas");
    expect([campos("producao_zurich"), campos("ranking_0_percentual"), campos("sem_ranking")]).toEqual([1, 1, 1]);
    expect([campos("socio_0_cpf"), campos("retem_inss"), campos("relacao_youse"), campos("patrimonio_liquido")]).toEqual([0, 0, 0, 0]);
    tela.desmontar();
  });

  it("spec 039: quando faltam sócios, mostra e envia só as perguntas da spec 039 ainda em aberto", async () => {
    stubBrowser("#tok-ficticio-socios-parcial");
    vi.spyOn(publico, "lerCompletar")
      .mockResolvedValueOnce({
        expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: true, socios_susep: [1],
        perguntas: ["producao_zurich", "patrimonio_liquido"],
      })
      .mockResolvedValueOnce({
        expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1],
        perguntas: [],
      });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);
    const enviarDados = vi.spyOn(publico, "completarDados").mockResolvedValueOnce(undefined);

    const tela = montar(<CompletarForm />);
    await flush();

    const campos = (nome: string) => tela.buscarTodos((n) => n.type === "input" && n.props.name === nome).length;
    expect(tela.texto()).toContain("Enviar dados dos sócios");
    expect([campos("socio_0_cpf"), campos("retem_inss"), campos("producao_zurich"), campos("patrimonio_liquido")]).toEqual([1, 2, 1, 1]);
    expect([campos("relacao_youse"), campos("ranking_0_percentual"), campos("sem_ranking")]).toEqual([0, 0, 0]);

    const marcarRadio = (name: string, value: string) => {
      const radio = tela.buscarTodos((n) => n.type === "input" && n.props.name === name && n.props.value === value)[0];
      expect(radio).toBeDefined();
      (radio.props.onChange as () => void)();
    };
    marcarRadio("socio_0_tipo", "com_susep");
    for (const [k, v] of [
      ["socio_0_nome", "Socio Ficticio"], ["socio_0_cpf", "00145678903"], ["socio_0_nascimento", "1980-05-20"],
      ["socio_0_rg", "1234567"], ["socio_0_rg_orgao", "SSP"], ["socio_0_rg_uf", "ES"], ["socio_0_rg_emissao", "2000-01-10"],
      ["socio_0_quota", "5000"], ["socio_0_susep", "SUSEP-PF"], ["socio_0_celular", "(27) 90000-0000"],
      ["socio_0_email", "socio@exemplo.com"], ["socio_0_cep", "29000-000"], ["socio_0_logradouro", "Rua Ficticia"],
      ["socio_0_numero", "10"], ["socio_0_bairro", "Centro"], ["socio_0_cidade", "Vitoria"], ["socio_0_uf", "ES"],
      ["producao_zurich", "0"], ["patrimonio_liquido", "1000"],
    ]) {
      preencherInput(tela, k, v);
    }
    marcarRadio("retem_inss", "nao");
    marcarRadio("outra_corretora", "nao");

    const formDados = tela.buscarTodos((n) => n.type === "form")[0];
    await (formDados.props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({ preventDefault: vi.fn() });
    await flush();

    expect(enviarDados).toHaveBeenCalledTimes(1);
    const [corpo] = enviarDados.mock.calls[0];
    expect(corpo).toMatchObject({ token: "tok-ficticio-socios-parcial", producao_zurich: 0, patrimonio_liquido: 1000 });
    expect(corpo).not.toHaveProperty("relacao_youse");
    expect(corpo).not.toHaveProperty("ranking_seguradoras");
    tela.desmontar();
  });

  it("spec 039: ranking traz aria-label com o rótulo visível e remover linha limpa os erros", async () => {
    stubBrowser("#tok-ficticio-ranking-erro");
    vi.spyOn(publico, "lerCompletar").mockResolvedValueOnce({
      expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1],
      perguntas: ["ranking_seguradoras"],
    });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    clicarBotao(tela, /Adicionar seguradora/i);
    await flush();

    const pct1 = tela.buscarTodos((n) => n.type === "input" && n.props.name === "ranking_0_percentual")[0];
    const pct2 = tela.buscarTodos((n) => n.type === "input" && n.props.name === "ranking_1_percentual")[0];
    expect(pct1.props["aria-label"]).toContain("Percentual (%)");
    expect(pct1.props["aria-label"]).toContain("1");
    expect(pct2.props["aria-label"]).toContain("Percentual (%)");
    expect(pct2.props["aria-label"]).toContain("2");

    // Erro na linha 1 (percentual inválido), linha 2 válida
    preencherInput(tela, "ranking_0_seguradora", "Seguradora A");
    preencherInput(tela, "ranking_0_percentual", "0");
    preencherInput(tela, "ranking_1_seguradora", "Seguradora B");
    preencherInput(tela, "ranking_1_percentual", "100");

    const formPerguntas = tela.buscarTodos((n) => n.type === "form")[0];
    await (formPerguntas.props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({ preventDefault: vi.fn() });
    await flush();

    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "ranking_0_percentual")[0].props["aria-invalid"]).toBe(true);

    // Ao remover a linha 1, a linha 2 vira linha 1 sem herdar o erro da anterior
    const btnRemover1 = tela.buscarTodos((n) => n.type === "button" && n.props["aria-label"] === "Remover seguradora 1 do ranking")[0];
    expect(btnRemover1).toBeDefined();
    (btnRemover1.props.onClick as () => void)();
    await flush();

    const pctRestante = tela.buscarTodos((n) => n.type === "input" && n.props.name === "ranking_0_percentual")[0];
    expect(pctRestante.props.value).toBe("100");
    expect(pctRestante.props["aria-invalid"]).toBeUndefined();
    expect(tela.buscarTodos((n) => n.type === "p" && n.props.id === "ranking_0_percentual-erro")).toHaveLength(0);

    // Novo envio volta a validar normalmente (agora 100% em Seguradora B passa)
    const enviarPerguntas = vi.spyOn(publico, "completarPerguntas").mockResolvedValueOnce(undefined);
    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({ preventDefault: vi.fn() });
    await flush();
    expect(enviarPerguntas).toHaveBeenCalledTimes(1);
    tela.desmontar();
  });

  it("em falha de rede (0) mostra volte em instantes e botão tentar de novo que repete as leituras", async () => {
    const { replaceState } = stubBrowser("#tok-ficticio-rede");
    const lerCompletar = vi
      .spyOn(publico, "lerCompletar")
      .mockRejectedValueOnce(new ErroPublico(0))
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1] });
    const requisitos = vi
      .spyOn(publico, "requisitos")
      .mockResolvedValueOnce(catalogoFicticio)
      .mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(replaceState).toHaveBeenCalledWith(null, "", "/cadastro/completar");
    expect(tela.texto()).toContain(VOLTE_EM_INSTANTES);
    const botoes = tela.buscarTodos(
      (n) => n.type === "button" && n.children.some((c) => c.kind === "text" && /tentar de novo/i.test(c.text)),
    );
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
    const lerCompletar = vi
      .spyOn(publico, "lerCompletar")
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1] })
      .mockResolvedValueOnce({ expira_em: "2026-12-31", documentos: [], socios: 1, faltam_dados: false, socios_susep: [1] });
    const requisitos = vi
      .spyOn(publico, "requisitos")
      .mockRejectedValueOnce(new ErroPublico(503))
      .mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    expect(tela.texto()).toContain(VOLTE_EM_INSTANTES);
    const botao = tela.buscarTodos((n) => n.type === "button")[0];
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
    expect(tela.buscarTodos((n) => n.type === "button")).toHaveLength(0);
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
    expect(tela.buscarTodos((n) => n.type === "button")).toHaveLength(1);
    tela.desmontar();
  });

  it("sem equipe (nulo ou ausente), o formulário atual fica idêntico", async () => {
    for (const equipe of [undefined, null] as const) {
      stubBrowser("#tok-sem-equipe");
      vi.spyOn(publico, "lerCompletar").mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [{ tipo: "contrato_social", max: 1 }],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: [],
        equipe,
      });
      vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);
      const completarSpy = vi.spyOn(publico, "completar").mockResolvedValueOnce(undefined);

      const tela = montar(<CompletarForm />);
      await flush();

      const texto = tela.texto();
      expect(texto).toContain("Por aqui você adiciona seguradoras: os dados já enviados não aparecem nem mudam.");
      expect(texto).toContain("Seguradoras a adicionar");
      expect(texto).toContain("Excelsior");
      expect(texto).toContain("Bradesco");
      expect(texto).toContain("Consentimento (LGPD)");
      expect(texto).toContain("Adicionar seguradoras");
      expect(texto).not.toContain("Confira os dados que a Schmid preencheu");
      expect(texto).not.toContain("Encontrou algum erro?");
      expect(tela.buscarTodos((n) => n.type === "textarea")).toHaveLength(0);

      const caixas = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox");
      expect(caixas).toHaveLength(6); // 2 seguradoras + 4 itens do aceite
      (caixas[0].props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
      await flush();
      const comCiencia = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox");
      expect(comCiencia).toHaveLength(7);

      const form = tela.buscarTodos((n) => n.type === "form")[0];
      await (form.props.onSubmit as (e: { preventDefault: () => void; currentTarget: { checkValidity: () => boolean } }) => Promise<void>)({
        preventDefault: vi.fn(),
        currentTarget: { checkValidity: () => true },
      });
      await flush();

      expect(completarSpy).toHaveBeenCalledTimes(1);
      expect(completarSpy.mock.calls[0][0]).toMatchObject({
        token: "tok-sem-equipe",
        seguradoras: ["excelsior"],
      });
      expect(completarSpy.mock.calls[0][0]).not.toHaveProperty("erro_apontado");
      expect(tela.texto()).toContain("Recebemos sua solicitação para completar o cadastro.");
      tela.desmontar();
      vi.restoreAllMocks();
    }
  });
});

describe("CompletarForm — pedido criado pela equipe (spec 044)", () => {
  function stubBrowserEquipe(hash = "#tok-equipe-ficticio") {
    const loc = { hash, pathname: "/cadastro/completar", origin: "https://portal.exemplo" };
    const replaceState = vi.fn((_s: unknown, _t: string, url: string) => {
      loc.hash = "";
      loc.pathname = url;
    });
    vi.stubGlobal("window", {
      location: loc,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      matchMedia: () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
    });
    vi.stubGlobal("history", { replaceState });
    return { loc, replaceState };
  }

  const dadosMascarados = {
    cnpj: "•••81",
    razao_social: "C••• F••• L•••",
    susep: "•••01",
    cep: "29•••-••0",
    logradouro: "R••• F•••",
    bairro: "C•••",
    cidade: "V•••",
    uf: "ES",
    contato_nome: "M••• F•••",
    email: "c••••@exemplo.com",
    telefone: "••••01",
    whatsapp: null,
  };

  it("mostra primeiro os dados mascarados só leitura, seguradoras desmarcadas e aceite desmarcado", async () => {
    stubBrowserEquipe();
    vi.spyOn(publico, "lerCompletar").mockResolvedValueOnce({
      expira_em: "2026-12-31",
      documentos: [{ tipo: "cartao_cnpj", max: 1 }],
      socios: 1,
      faltam_dados: false,
      socios_susep: [1],
      perguntas: [],
      equipe: {
        dados: dadosMascarados,
        seguradoras: ["bradesco"],
      },
    });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);

    const tela = montar(<CompletarForm />);
    await flush();

    const texto = tela.texto();
    const posDados = texto.indexOf("Confira os dados que a Schmid preencheu");
    const posSeguradoras = texto.indexOf("Seguradoras para aceite");
    const posAceite = texto.indexOf("Consentimento (LGPD)");
    const posErro = texto.indexOf("Encontrou algum erro?");
    expect(posDados).toBeGreaterThan(-1);
    expect(posDados).toBeLessThan(posSeguradoras);
    expect(posSeguradoras).toBeLessThan(posAceite);
    expect(posAceite).toBeLessThan(posErro);

    // Dados mascarados vêm como estão, sem inputs editáveis para eles
    expect(texto).toContain("•••81");
    expect(texto).toContain("C••• F••• L•••");
    expect(texto).toContain("c••••@exemplo.com");
    expect(texto).toContain("ES");
    expect(texto).toContain("—");
    for (const nome of ["cnpj", "razao_social", "email", "telefone"]) {
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome)).toHaveLength(0);
    }

    // Só as seguradoras que aguardam aceite aparecem, todas desmarcadas
    expect(texto).toContain("Bradesco");
    expect(texto).not.toContain("Excelsior");
    expect(texto).toContain("política de privacidade");
    const caixas = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox");
    expect(caixas).toHaveLength(5); // 1 seguradora + 4 itens do aceite
    for (const c of caixas) expect(c.props.checked).toBe(false);

    tela.desmontar();
  });

  it("exige marcar aceite quando escolhe seguradora e aceita parcialmente com volta ao link", async () => {
    stubBrowserEquipe();
    vi.spyOn(publico, "lerCompletar")
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: [],
        equipe: { dados: dadosMascarados, seguradoras: ["excelsior", "bradesco"] },
      })
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: [],
        equipe: { dados: dadosMascarados, seguradoras: ["bradesco"] },
      })
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: [],
        equipe: { dados: dadosMascarados, seguradoras: [] },
      });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);
    const enviar = vi.spyOn(publico, "completar").mockResolvedValue(undefined);

    const tela = montar(<CompletarForm />);
    await flush();

    // Marca apenas Excelsior (1 de 2)
    const caixaExcelsior = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox")[0];
    (caixaExcelsior.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    await flush();

    // Tentar enviar sem marcar consentimento bloqueia
    const form = tela.buscarTodos((n) => n.type === "form")[0];
    await (form.props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({ preventDefault: vi.fn() });
    await flush();
    expect(enviar).not.toHaveBeenCalled();
    expect(tela.texto()).toContain("Marque todos os itens do consentimento.");

    // Marca os 5 itens de aceite (4 padrão + Ciência da Excelsior)
    const itensAceite = tela.buscarTodos(
      (n) => n.type === "input" && n.props.type === "checkbox" && typeof n.props.name === "string",
    );
    expect(itensAceite).toHaveLength(5);
    for (const item of itensAceite) {
      expect(item.props.checked).toBe(false);
      (item.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    }
    await flush();

    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();

    expect(enviar).toHaveBeenCalledTimes(1);
    expect(enviar.mock.calls[0][0]).toMatchObject({
      token: "tok-equipe-ficticio",
      seguradoras: ["excelsior"],
      aceite: { seguradoras_ciencia: ["excelsior"] },
    });
    expect(tela.texto()).toContain("Recebemos seu aceite para o cadastro.");
    expect(tela.texto()).toContain("Ainda há 1 seguradora aguardando aceite");

    // Pode voltar e aceitar o restante enquanto o link valer
    clicarBotao(tela, "Aceitar seguradoras");
    await flush();
    expect(tela.texto()).toContain("Bradesco");
    expect(tela.texto()).not.toContain("Excelsior");

    const caixaBradesco = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox")[0];
    (caixaBradesco.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    await flush();
    const aceiteRestante = tela.buscarTodos(
      (n) => n.type === "input" && n.props.type === "checkbox" && typeof n.props.name === "string",
    );
    for (const item of aceiteRestante) {
      expect(item.props.checked).toBe(false);
      (item.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    }
    await flush();

    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();
    expect(enviar).toHaveBeenCalledTimes(2);
    expect(enviar.mock.calls[1][0]).toMatchObject({
      token: "tok-equipe-ficticio",
      seguradoras: ["bradesco"],
      aceite: { seguradoras_ciencia: ["bradesco"] },
    });
    expect(tela.texto()).not.toContain("Aceitar seguradoras");
    tela.desmontar();
  });

  it("permite enviar erro_apontado sozinho (sem aceite) e valida limite de 1000 caracteres", async () => {
    stubBrowserEquipe();
    vi.spyOn(publico, "lerCompletar").mockResolvedValue({
      expira_em: "2026-12-31",
      documentos: [],
      socios: 1,
      faltam_dados: false,
      socios_susep: [1],
      perguntas: [],
      equipe: { dados: dadosMascarados, seguradoras: ["excelsior"] },
    });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);
    const enviar = vi.spyOn(publico, "completar").mockResolvedValueOnce(undefined);

    const tela = montar(<CompletarForm />);
    await flush();

    const textarea = tela.buscarTodos((n) => n.type === "textarea" && n.props.name === "erro_apontado")[0];
    expect(textarea.props.maxLength).toBe(1000);

    // Acima de 1000 caracteres bloqueia
    (textarea.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "a".repeat(1001) } });
    await flush();
    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();
    expect(enviar).not.toHaveBeenCalled();
    expect(tela.texto()).toContain("no máximo 1000 caracteres");

    // Texto válido enviado sozinho (sem seguradoras nem aceite)
    (tela.buscarTodos((n) => n.type === "textarea")[0].props.onChange as (e: { target: { value: string } }) => void)({
      target: { value: "  O telefone mudou  " },
    });
    await flush();
    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();

    expect(enviar).toHaveBeenCalledTimes(1);
    expect(enviar.mock.calls[0][0]).toEqual({
      token: "tok-equipe-ficticio",
      erro_apontado: "O telefone mudou",
    });
    expect(tela.texto()).toContain("Recebemos o apontamento de erro");
    tela.desmontar();
  });

  it("envia erro_apontado junto com o aceite e perguntas em aberto (INSS, outra corretora, PEP)", async () => {
    stubBrowserEquipe();
    vi.spyOn(publico, "lerCompletar")
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: ["retem_inss", "outra_corretora", "pep"],
        equipe: { dados: dadosMascarados, seguradoras: ["excelsior"] },
      })
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: ["retem_inss", "outra_corretora", "pep"],
        equipe: { dados: dadosMascarados, seguradoras: [] },
      })
      .mockResolvedValueOnce({
        expira_em: "2026-12-31",
        documentos: [],
        socios: 1,
        faltam_dados: false,
        socios_susep: [1],
        perguntas: [],
        equipe: { dados: dadosMascarados, seguradoras: [] },
      });
    vi.spyOn(publico, "requisitos").mockResolvedValueOnce(catalogoFicticio);
    const enviarAceite = vi.spyOn(publico, "completar").mockResolvedValueOnce(undefined);
    const enviarPerguntas = vi.spyOn(publico, "completarPerguntas").mockResolvedValueOnce(undefined);

    const tela = montar(<CompletarForm />);
    await flush();

    // Perguntas em aberto (INSS, outra corretora e PEP) renderizadas com os componentes atuais
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "retem_inss")).toHaveLength(2);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "outra_corretora")).toHaveLength(2);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "pep")).toHaveLength(2);

    // Aceita Excelsior + aponta erro no mesmo envio
    const caixa = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox")[0];
    (caixa.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    await flush();
    for (const item of tela.buscarTodos(
      (n) => n.type === "input" && n.props.type === "checkbox" && typeof n.props.name === "string",
    )) {
      (item.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    }
    const textarea = tela.buscarTodos((n) => n.type === "textarea" && n.props.name === "erro_apontado")[0];
    (textarea.props.onChange as (e: { target: { value: string } }) => void)({
      target: { value: "Complemento do endereço mudou" },
    });
    await flush();

    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();

    expect(enviarAceite).toHaveBeenCalledTimes(1);
    expect(enviarAceite.mock.calls[0][0]).toMatchObject({
      token: "tok-equipe-ficticio",
      seguradoras: ["excelsior"],
      erro_apontado: "Complemento do endereço mudou",
    });
    expect(tela.texto()).toContain("Recebemos seu aceite e o apontamento de erro.");

    // Responde às perguntas em aberto na tela pós-aceite
    for (const nome of ["retem_inss", "outra_corretora", "pep"]) {
      const nao = tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.value === "nao")[0];
      (nao.props.onChange as () => void)();
    }
    await flush();
    await (tela.buscarTodos((n) => n.type === "form")[0].props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({
      preventDefault: vi.fn(),
    });
    await flush();

    expect(enviarPerguntas).toHaveBeenCalledTimes(1);
    expect(enviarPerguntas.mock.calls[0][0]).toEqual({
      token: "tok-equipe-ficticio",
      retem_inss: false,
      retem_inss_seguradora: null,
      retem_inss_cnpj: null,
      outra_corretora: false,
      outras_corretoras_cnpj: [],
      pep: false,
    });
    tela.desmontar();
  });
});

describe("CadastroForm — assistente de 5 etapas (navegação, foco, acessibilidade e rascunho)", () => {
  it.each([
    ["sim", "Lucro Real", "Se é optante pelo Simples, o regime é Simples Nacional.", "Simples Nacional"],
    ["nao", "Simples Nacional", "Se não é optante pelo Simples, escolha outro regime tributário.", "Lucro Real"],
  ])("valida o regime quando a opção pelo Simples é %s", async (simples, regime, mensagem, corrigido) => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);
    const opcao = tela.buscarTodos((n) => n.type === "input" && n.props.name === "simples" && n.props.value === simples)[0];
    (opcao.props.onChange as () => void)();
    const escolherRegime = (value: string) => {
      const campo = tela.buscarTodos((n) => n.type === "select" && n.props.name === "regime_tributario")[0];
      (campo.props.onChange as (e: { target: { value: string } }) => void)({ target: { value } });
    };
    escolherRegime(regime);
    clicarBotao(tela, /^Continuar$/);
    expect(tela.texto()).toContain(mensagem);
    expect(tela.buscarTodos((n) => n.type === "select" && n.props.name === "regime_tributario")[0].props["aria-invalid"]).toBe(true);

    escolherRegime(corrigido);
    clicarBotao(tela, /^Continuar$/);
    expect(tela.texto()).not.toContain(mensagem);
    tela.desmontar();
  });

  it("exibe aviso de preparo e bloqueia Continuar na etapa 1 sem CNPJ válido", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    expect(tela.texto()).toContain("Cerca de 3 minutos");
    expect(tela.texto()).toContain("cartão CNPJ e o comprovante bancário");
    expect(tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-cnpj")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-seguradoras")).toHaveLength(0);

    clicarBotao(tela, /Continuar/i);
    await flush();

    expect(tela.texto()).toContain("CNPJ inválido. Confira os 14 números.");
    expect(tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-cnpj")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-seguradoras")).toHaveLength(0);

    tela.desmontar();
  });

  it("com CNPJ válido avança para Etapa 2 de 5, foca o título, anuncia via aria-live e Voltar preserva os valores", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    await concluirEtapa1SemSalvar(tela);

    const tituloEtapa2 = tela.buscarTodos((n) => n.type === "h2" && n.props.id === "etapa-seguradoras-titulo")[0];
    expect(tituloEtapa2).toBeDefined();
    expect(tituloEtapa2.dom.textContent).toContain("Etapa 2 de 5");
    expect(tituloEtapa2.dom.focus).toHaveBeenCalledTimes(1);

    const live = tela.buscarTodos((n) => n.type === "p" && n.props["aria-live"] === "polite")[0];
    expect(live).toBeDefined();
    expect(live.dom.textContent).toContain("Etapa 2 de 5");

    // Etapa 2: cards com role="checkbox", sem filtro de ramos (FILTRO_RAMOS_ATIVO = false) e sem "selecionar todas"
    expect(tela.texto()).not.toContain("Selecionar todas");
    expect(tela.texto()).not.toContain("Todos os ramos");
    expect(tela.texto()).not.toContain("Selecionar as deste ramo");

    const cardExcelsior = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    expect(cardExcelsior.props["aria-checked"]).toBe(false);
    (cardExcelsior.props.onClick as () => void)();
    await flush();

    const cardExcelsiorMarcado = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    expect(cardExcelsiorMarcado.props["aria-checked"]).toBe(true);

    // Voltar para Etapa 1 preserva o CNPJ e retornar à Etapa 2 preserva a seguradora escolhida
    clicarBotao(tela, /Voltar/i);
    await flush();
    const campoCnpj = tela.buscarTodos((n) => n.type === "input" && n.props.name === "cnpj")[0];
    expect(campoCnpj.props.value).toBe(CNPJ_FICTICIO);

    clicarBotao(tela, /Continuar/i);
    await flush();
    const cardAindaMarcado = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    expect(cardAindaMarcado.props["aria-checked"]).toBe(true);

    tela.desmontar();
  });

  it("respeita prefers-reduced-motion sem animação de transição entre etapas", async () => {
    stubWindow({ reduzido: true });
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();

    expect(tela.buscarTodos((n) => n.props["data-etapa-transicao"] === "reduzido")).toHaveLength(1);
    tela.desmontar();
  });
});

describe("CadastroForm — endereço por CEP, preservação de número/complemento, fallback manual e comprovante bancário", () => {
  it("começa sem campos manuais de endereço (só CEP) na etapa 3 e sempre lista comprovante bancário na etapa 4", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);

    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "cep")).toHaveLength(1);
    for (const nome of ["logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome)).toHaveLength(0);
    }

    // Preenche mínimos da etapa 3 para avançar à etapa 4 (documentos)
    preencherInput(tela, "razao_social", "Corretora Exemplo Ltda");
    clicarBotao(tela, /Continuar/i);
    await flush();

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
    await irAteEtapaDados(tela);

    preencherInput(tela, "cep", "29050-000");
    await flush();

    expect(consultarCep).toHaveBeenCalledWith("29050000");
    expect(tela.texto()).toContain("Rua Ficticia das Flores");
    expect(tela.texto()).toContain("Centro");
    expect(tela.texto()).toContain("Vitoria/ES");

    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "bairro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "numero" && n.props.type !== "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("trocar o CEP NÃO apaga o número nem o complemento já digitados (nem em novo CEP nem em falha 404)", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const consultarCep = vi
      .spyOn(publico, "cep")
      .mockResolvedValueOnce({
        cep: "29050000",
        logradouro: "Rua Ficticia A",
        bairro: "Centro",
        cidade: "Vitoria",
        uf: "ES",
      })
      .mockResolvedValueOnce({
        cep: "29010935",
        logradouro: "Avenida Ficticia B",
        bairro: "Praia",
        cidade: "Vitoria",
        uf: "ES",
      })
      .mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);

    // 1. Consulta primeiro CEP e digita número e complemento
    preencherInput(tela, "cep", "29050-000");
    await flush();
    preencherInput(tela, "numero", "250");
    preencherInput(tela, "complemento", "Sala 10");

    // 2. Troca para um segundo CEP válido (passando por estado intermediário de 7 dígitos)
    preencherInput(tela, "cep", "29010-93");
    await flush();
    preencherInput(tela, "cep", "29010-935");
    await flush();

    expect(consultarCep).toHaveBeenCalledTimes(2);
    expect(tela.texto()).toContain("Avenida Ficticia B");
    const hidden = (nome: string) =>
      tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type === "hidden")[0]?.props.value;
    expect(hidden("logradouro")).toBe("Avenida Ficticia B");
    expect(hidden("bairro")).toBe("Praia");
    const inputNumero = tela.buscarTodos((n) => n.type === "input" && n.props.name === "numero" && n.props.type !== "hidden")[0];
    const inputComplemento = tela.buscarTodos((n) => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")[0];
    expect(inputNumero.props.value).toBe("250");
    expect(inputComplemento.props.value).toBe("Sala 10");

    // 3. Troca para CEP inexistente (404 -> modo manual): número e complemento seguem preservados
    preencherInput(tela, "cep", "29099-999");
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    const numeroManual = tela.buscarTodos((n) => n.type === "input" && n.props.name === "numero" && n.props.type !== "hidden")[0];
    const complementoManual = tela.buscarTodos((n) => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")[0];
    expect(numeroManual.props.value).toBe("250");
    expect(complementoManual.props.value).toBe("Sala 10");

    tela.desmontar();
  });

  it("em falha de CEP (404/503/429) libera a digitação manual dos campos de endereço", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cep").mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);

    preencherInput(tela, "cep", "29099999");
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    for (const nome of ["cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(1);
    }

    tela.desmontar();
  });
});

describe("EnvioDocumentos — sempre pede comprovante_bancario", () => {
  it("mesmo com lista vazia da seguradora, renderiza upload de comprovante_bancario com texto de ajuda", () => {
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={[]} />);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.id === "doc-comprovante_bancario")).toHaveLength(1);
    expect(tela.texto()).toContain("Comprovante de dados bancários");
    expect(tela.texto()).toContain("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.");
    tela.desmontar();
  });
});

describe("CadastroForm — pagamento só por conta bancária", () => {
  it("a etapa 5 mostra só os campos da conta, sem seletor nem campos de PIX", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);
    preencherInput(tela, "razao_social", "Corretora Exemplo Ltda");
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Continuar/i);
    await flush();

    const nomes = (n: string) => tela.buscarTodos((x) => x.type === "input" && x.props.name === n && x.props.type !== "hidden");
    for (const nome of ["banco_codigo", "agencia", "conta", "digito"]) expect(nomes(nome)).toHaveLength(1);
    for (const nome of ["pagamento", "pix_tipo", "pix_chave"]) expect(nomes(nome)).toHaveLength(0);
    expect(tela.buscarTodos((x) => x.type === "select" && x.props.name === "pix_tipo")).toHaveLength(0);
    expect(tela.texto()).not.toMatch(/PIX/);

    tela.desmontar();
  });
});

describe("EnvioDocumentos — envio com confirmação", () => {
  const arquivo = (nome: string, tamanho = 2048) => new File([new Uint8Array(tamanho).fill(1)], nome, { type: "application/pdf" });
  function escolher(tela: ReturnType<typeof montar>, tipo: string, ...arqs: File[]) {
    for (const a of arqs) {
      const campo = tela.buscarTodos((n) => n.type === "input" && n.props.id === `doc-${tipo}`)[0];
      (campo.props.onChange as (e: unknown) => void)({ currentTarget: { files: [a], value: "x" } });
    }
  }
  const botao = (tela: ReturnType<typeof montar>, rotulo: RegExp) =>
    tela.buscarTodos((n) => n.type === "button" && rotulo.test(n.dom.textContent + String(n.props["aria-label"] ?? "")))[0];
  const docs = [{ tipo: "contrato_social", max: 3 }, { tipo: "cartao_cnpj", max: 1 }];

  it("escolher não envia: lista nome, tamanho e Remover; remover tira da lista", async () => {
    const enviar = vi.spyOn(documentosLib, "enviarDocumento").mockResolvedValue("id-ficticio");
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("contrato.pdf"));
    await flush();
    expect(enviar).not.toHaveBeenCalled();
    expect(tela.texto()).toContain("contrato.pdf");
    expect(tela.texto()).toContain("2 KB");
    expect(tela.texto()).toContain("1 arquivo em 1 documento");
    (botao(tela, /Remover contrato\.pdf de Contrato social/).props.onClick as () => void)();
    await flush();
    expect(tela.texto()).toContain("contrato.pdf removido de Contrato social.");
    expect(tela.texto()).not.toContain("2 KB");
    expect(tela.texto()).toContain("Nenhum arquivo escolhido");
    tela.desmontar();
  });

  it("documento de 1 arquivo: nova escolha troca a anterior", async () => {
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "cartao_cnpj", arquivo("a.pdf"));
    escolher(tela, "cartao_cnpj", arquivo("b.pdf"));
    await flush();
    expect(tela.texto()).toContain("b.pdf");
    expect(tela.texto()).not.toContain("a.pdf");
    tela.desmontar();
  });

  it("Enviar documentos envia todos de uma vez e só então marca como recebido", async () => {
    const enviar = vi.spyOn(documentosLib, "enviarDocumento").mockResolvedValue("id-ficticio");
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("c1.pdf"), arquivo("c2.pdf"));
    escolher(tela, "cartao_cnpj", arquivo("cnpj.pdf"));
    await flush();
    expect(tela.texto()).toContain("3 arquivos em 2 documentos");
    expect(tela.texto()).not.toContain("recebido");
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(enviar).toHaveBeenCalledTimes(3);
    expect(enviar.mock.calls.map((c) => c[1])).toEqual(["contrato_social", "contrato_social", "cartao_cnpj"]);
    expect(tela.texto()).toContain("3 arquivos recebidos");
    expect(tela.texto()).toContain("· recebido");
    tela.desmontar();
  });

  it("erro parcial: o arquivo com falha fica com mensagem e Remover; os outros são recebidos", async () => {
    vi.spyOn(documentosLib, "enviarDocumento")
      .mockResolvedValueOnce("id-ok")
      .mockRejectedValueOnce(new ErroPublico(413));
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("ok.pdf"), arquivo("grande.pdf"));
    await flush();
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(tela.texto()).toContain("1 de 2 arquivos recebidos. 1 com erro");
    expect(tela.texto()).toContain("passa de 10 MB");
    expect(botao(tela, /Remover grande\.pdf/)).toBeDefined();
    expect(botao(tela, /Remover grande\.pdf/)).toBeDefined();
    tela.desmontar();
  });

  async function receber(tela: ReturnType<typeof montar>) {
    escolher(tela, "contrato_social", arquivo("c1.pdf"));
    await flush();
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(tela.texto()).toContain("· recebido");
  }

  it("falha de rede: confere a lista; se o arquivo consta, fica recebido sem reenviar", async () => {
    const enviar = vi.spyOn(documentosLib, "enviarDocumento").mockRejectedValue(new ErroPublico(0));
    const listar = vi.spyOn(documentosLib, "listarDocumentos").mockResolvedValue([{ id: "id-no-servidor", tipo: "contrato_social", tamanho: 2048 }]);
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("c1.pdf"));
    await flush();
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(listar).toHaveBeenCalledWith("tok-ficticio");
    expect(enviar).toHaveBeenCalledTimes(1);
    expect(tela.texto()).toContain("· recebido");
    expect(tela.texto()).toContain("1 arquivo recebido");
    tela.desmontar();
  });

  it("falha de rede e arquivo fora da lista: erro com aviso de confirmar antes de reenviar", async () => {
    vi.spyOn(documentosLib, "enviarDocumento").mockRejectedValue(new ErroPublico(0));
    vi.spyOn(documentosLib, "listarDocumentos").mockResolvedValue([]);
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("c1.pdf"));
    await flush();
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(tela.texto()).toContain("Pode ter sido recebido; confira a lista antes de reenviar.");
    expect(tela.texto()).not.toContain("· recebido");
    tela.desmontar();
  });

  it("falha de rede também na conferência: mantém o aviso", async () => {
    vi.spyOn(documentosLib, "enviarDocumento").mockRejectedValue(new ErroPublico(0));
    vi.spyOn(documentosLib, "listarDocumentos").mockRejectedValue(new ErroPublico(0));
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    escolher(tela, "contrato_social", arquivo("c1.pdf"));
    await flush();
    (botao(tela, /Enviar documentos/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(tela.texto()).toContain("Pode ter sido recebido");
    tela.desmontar();
  });

  it("201 sem id no JSON é tratado como falha de rede (confere a lista)", async () => {
    class Xhr {
      status = 201; responseText = "{}"; upload = {} as { onprogress?: unknown };
      onload: () => void = () => {}; onerror: () => void = () => {};
      open() {} setRequestHeader() {} send() { this.onload(); }
    }
    vi.stubGlobal("XMLHttpRequest", Xhr);
    const erro = await documentosLib.enviarDocumento("tok-ficticio", "contrato_social", arquivo("c1.pdf"), "t", () => {}).catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ErroPublico);
    expect((erro as ErroPublico).status).toBe(0);
    vi.unstubAllGlobals();
  });

  it("arquivo já recebido: Remover pede confirmação e apaga no servidor", async () => {
    vi.spyOn(documentosLib, "enviarDocumento").mockResolvedValue("id-do-servidor");
    const apagar = vi.spyOn(documentosLib, "removerDocumento").mockResolvedValue();
    const confirmar = vi.fn().mockReturnValueOnce(false).mockReturnValue(true);
    vi.stubGlobal("confirm", confirmar);
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    await receber(tela);
    (botao(tela, /Remover c1\.pdf/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(apagar).not.toHaveBeenCalled(); // confirmação recusada
    expect(tela.texto()).toContain("· recebido");
    (botao(tela, /Remover c1\.pdf/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(apagar).toHaveBeenCalledWith("tok-ficticio", "id-do-servidor", expect.any(String));
    expect(tela.texto()).toContain("c1.pdf removido de Contrato social.");
    expect(tela.texto()).toContain("Nenhum arquivo escolhido");
    vi.unstubAllGlobals();
    tela.desmontar();
  });

  it("remoção recusada pelo servidor mantém o arquivo e mostra o motivo", async () => {
    vi.spyOn(documentosLib, "enviarDocumento").mockResolvedValue("id-do-servidor");
    vi.spyOn(documentosLib, "removerDocumento").mockRejectedValue(new ErroPublico(422, "pedido_fechado"));
    vi.stubGlobal("confirm", () => true);
    const tela = montar(<EnvioDocumentos token="tok-ficticio" documentos={docs} />);
    await receber(tela);
    (botao(tela, /Remover c1\.pdf/).props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 50));
    expect(tela.texto()).toContain("já foi enviado à seguradora");
    expect(tela.texto()).toContain("· recebido");
    vi.unstubAllGlobals();
    tela.desmontar();
  });
});

describe("Foco da corretora", () => {
  it("inclui Saúde e benefícios e Consórcio", async () => {
    const { SEGMENTS } = await import("./cadastro/etapa-dados");
    expect(SEGMENTS).toContain("Saúde e benefícios");
    expect(SEGMENTS).toContain("Consórcio");
  });
});

describe("CadastroForm — endereço da Receita completo, parcial e 422 em campo de endereço", () => {
  it("Receita completa (CEP, logradouro, bairro, cidade e UF): exibe card na etapa 1 e só leitura na etapa 3", async () => {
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
      susep: "ok",
      susep_codigo: "900000001", // número fictício (o backend lê do protocolo, nunca o corretorId)
      susep_situacao: "ATIVO",
    });

    const tela = montar(<CadastroForm />);
    await flush();

    // Etapa 1: consulta CNPJ mostra card da corretora preenchido
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();
    expect(tela.texto()).toContain("Corretora Ficticia Ltda");
    expect(tela.texto()).toContain("Rua Exemplo, 100");
    expect(tela.texto()).toContain("900000001");

    // Avança para Etapa 2 -> escolhe Excelsior -> Etapa 3
    await concluirEtapa1SemSalvar(tela);
    await flush();
    const cardExcelsior = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    (cardExcelsior.props.onClick as () => void)();
    clicarBotao(tela, /Continuar/i);
    await flush();

    expect(tela.texto()).toContain("Endereço da Receita");
    expect(tela.texto()).toContain("Rua Exemplo, 100");
    expect(tela.texto()).toContain("Centro · Vitoria/ES · CEP 29050-000");
    const susep = tela.buscarTodos((n) => n.type === "input" && n.props.name === "susep");
    expect(susep.length).toBeGreaterThan(0);
    expect(susep.every((n) => n.props.value === "900000001")).toBe(true);

    for (const nome of ["cep", "logradouro", "numero", "bairro", "cidade", "uf"]) {
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type === "hidden")).toHaveLength(1);
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(0);
    }
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("Receita com todos os dados: preenche contato e Simples, mostra resumo e avisa situação não ATIVA", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Ficticia Ltda",
      endereco: null,
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
      nome_fantasia: "Ficticia Seguros",
      situacao_cadastral: "BAIXADA",
      data_situacao_cadastral: "2005-11-03",
      data_abertura: "2001-02-01",
      natureza_juridica: "Sociedade Empresária Limitada",
      porte: "MICRO EMPRESA",
      capital_social: 10000,
      cnae_principal: { codigo: "6622-3/00", descricao: "Corretores e agentes de seguros" },
      cnaes_secundarios: [{ codigo: "6630-4/00", descricao: null }],
      telefones: ["2733334444"],
      email: "contato@exemplo.test",
      socios: [{ qualificacao: "Sócio-Administrador" }, { qualificacao: "Sócio-Administrador" }],
      simples: true,
      mei: false,
    });

    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();

    const valor = (nome: string) =>
      tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")[0].props.value;
    expect(valor("email")).toBe("contato@exemplo.test");
    expect(valor("telefone")).toBe("2733334444");
    for (const trecho of [
      "A Receita informa este CNPJ como BAIXADA",
      "Ficticia Seguros",
      "BAIXADA desde 03/11/2005",
      "01/02/2001",
      "MICRO EMPRESA",
      "Sociedade Empresária Limitada",
      "6622-3/00 Corretores e agentes de seguros",
      "6630-4/00",
      "2 sócios: Sócio-Administrador",
    ]) {
      expect(tela.texto()).toContain(trecho);
    }

    await concluirEtapa1SemSalvar(tela);
    await flush();
    const cardExcelsior = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    (cardExcelsior.props.onClick as () => void)();
    clicarBotao(tela, /Continuar/i);
    await flush();
    const simples = tela.buscarTodos((n) => n.type === "input" && n.props.name === "simples" && n.props.checked === true);
    expect(simples.map((n) => n.props.value)).toEqual(["sim"]);

    tela.desmontar();
  });

  it("trocar o CNPJ desfaz Simples, e-mail e telefone autopreenchidos e preserva o que foi digitado", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Ficticia Ltda",
      endereco: null,
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
      telefones: ["2733334444"],
      email: "contato@exemplo.test",
      simples: true,
    });

    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();
    const valor = (nome: string) =>
      tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")[0].props.value;
    expect(valor("telefone")).toBe("2733334444");
    preencherInput(tela, "email", "editado@exemplo.test"); // edição depois da resposta fica

    preencherInput(tela, "cnpj", "11.444.777/0001-61");
    await flush();
    expect(valor("email")).toBe("editado@exemplo.test");
    expect(valor("telefone")).toBe("");

    await concluirEtapa1SemSalvar(tela);
    await flush();
    const cardExcelsior = tela.buscarTodos(
      (n) => n.type === "button" && n.props.role === "checkbox" && n.props["data-seguradora-card"] === "excelsior",
    )[0];
    (cardExcelsior.props.onClick as () => void)();
    clicarBotao(tela, /Continuar/i);
    await flush();
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "simples" && n.props.checked === true)).toHaveLength(0);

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
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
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
    await irAteEtapaDados(tela, { consultarCnpj: true });

    expect(tela.texto()).toContain("Endereço parcial da Receita");
    expect(tela.texto()).toContain("Vitoria/ES");
    const campoCep = tela.buscarTodos((n) => n.type === "input" && n.props.name === "cep" && n.props.type !== "hidden")[0];
    expect(campoCep).toBeDefined();
    expect(campoCep.props.value).toBe("29050-000");
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "numero" && n.props.type === "hidden")).toHaveLength(1);

    clicarBotao(tela, /Buscar CEP/i);
    await flush();

    expect(consultarCep).toHaveBeenCalledWith("29050000");
    expect(tela.texto()).toContain("Endereço pelo CEP");
    expect(tela.texto()).toContain("Avenida Exemplo Ficticia, 100");
    expect(tela.texto()).toContain("Praia Ficticia · Vitoria/ES");
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "bairro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "numero" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "complemento" && n.props.type !== "hidden")).toHaveLength(1);

    tela.desmontar();
  });

  it("trocar o CNPJ descarta número e complemento digitados para a corretora anterior (CEP após Receita parcial)", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const semNumero = {
      receita: "ok" as const,
      razao_social: "Corretora Parcial Ltda",
      endereco: { cep: "29050000", logradouro: null, numero: null, complemento: null, bairro: null, municipio: "Vitoria", uf: "ES" },
      susep: "ok" as const,
      susep_codigo: null,
      susep_situacao: "ATIVO",
    };
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce(semNumero).mockResolvedValueOnce(semNumero);
    vi.spyOn(publico, "cep").mockResolvedValue({
      cep: "29050000",
      logradouro: "Rua Ficticia A",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
    });

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela, { consultarCnpj: true });

    clicarBotao(tela, /Buscar CEP/i);
    await flush();
    preencherInput(tela, "numero", "77");
    preencherInput(tela, "complemento", "Sala 9");

    // Volta à etapa 1, troca o CNPJ e busca novamente
    clicarBotao(tela, /Voltar/i);
    await flush();
    clicarBotao(tela, /Voltar/i);
    await flush();
    preencherInput(tela, "cnpj", "11.444.777/0001-61");
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();

    // Avança de volta à etapa 3 (seguradora já escolhida) e busca CEP
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Buscar CEP/i);
    await flush();

    for (const nome of ["numero", "complemento"]) {
      const campos = tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden");
      expect(campos).toHaveLength(1);
      expect(campos[0].props.value).toBe("");
    }

    tela.desmontar();
  });

  it("digitar o número, trocar o CNPJ e receber endereço da Receita sem número deixa o campo vazio", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cep").mockResolvedValueOnce({
      cep: "29050000",
      logradouro: "Rua Ficticia Anterior",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
    });
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      receita: "ok",
      razao_social: "Corretora Nova Sem Numero Ltda",
      endereco: {
        cep: "29010935",
        logradouro: "Avenida Nova Ficticia",
        numero: null,
        complemento: null,
        bairro: "Praia",
        municipio: "Vitoria",
        uf: "ES",
      },
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
    });

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela);

    preencherInput(tela, "cep", "29050-000");
    await flush();
    preencherInput(tela, "numero", "77");
    preencherInput(tela, "complemento", "Sala 9");

    // Volta à etapa 1, troca o CNPJ e recebe endereço completo da Receita sem número
    clicarBotao(tela, /Voltar/i);
    await flush();
    clicarBotao(tela, /Voltar/i);
    await flush();
    preencherInput(tela, "cnpj", "11.444.777/0001-61");
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();

    // Retorna à etapa 3 e verifica que número e complemento vêm vazios
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Continuar/i);
    await flush();

    expect(tela.texto()).toContain("Endereço da Receita");
    expect(tela.texto()).toContain("Avenida Nova Ficticia");
    for (const nome of ["numero", "complemento"]) {
      const campos = tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden");
      expect(campos).toHaveLength(1);
      expect(campos[0].props.value).toBe("");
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
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
    });
    vi.spyOn(publico, "cep").mockRejectedValueOnce(new ErroPublico(404));

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela, { consultarCnpj: true });

    preencherInput(tela, "cep", "29099999");
    await flush();

    expect(tela.texto()).toContain("CEP não encontrado");
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "cidade" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "cidade" && n.props.type !== "hidden")).toHaveLength(0);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "uf" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "uf" && n.props.type !== "hidden")).toHaveLength(0);
    for (const nome of ["logradouro", "numero", "complemento", "bairro"]) {
      expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === nome && n.props.type !== "hidden")).toHaveLength(1);
    }

    tela.desmontar();
  });

  it("422 campo_invalido em logradouro navega de volta à etapa 3 e libera a edição do campo mesmo com endereço da Receita", async () => {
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
      susep: "ok",
      susep_codigo: null,
      susep_situacao: "ATIVO",
    });
    vi.spyOn(publico, "criarPedido").mockRejectedValueOnce(new ErroPublico(422, "logradouro"));
    const FormDataOriginal = FormData;
    vi.stubGlobal(
      "FormData",
      class extends FormDataOriginal {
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
      },
    );

    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela, { consultarCnpj: true });

    // Antes do 422, logradouro está oculto (só leitura)
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type !== "hidden")).toHaveLength(0);

    // Avança até a Etapa 5 e preenche a conta (spec 020: banco só na etapa 5)
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Continuar/i);
    await flush();
    preencherInput(tela, "banco_codigo", "341");
    preencherInput(tela, "agencia", "1234");
    preencherInput(tela, "conta", "56789");
    preencherInput(tela, "digito", "0");

    // Marca todos os checkboxes de consentimento na Etapa 5
    const aceites = tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox");
    expect(aceites.length).toBeGreaterThanOrEqual(5);
    for (const cb of aceites) {
      (cb.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    }
    await flush();

    const formEl = tela.buscarTodos((n) => n.type === "form")[0];
    const fakeForm = { querySelectorAll: () => [] } as unknown as HTMLFormElement;
    await (formEl.props.onSubmit as (e: { preventDefault: () => void; currentTarget: HTMLFormElement }) => Promise<void>)({
      preventDefault: vi.fn(),
      currentTarget: fakeForm,
    });
    await flush();

    // Após o 422 em logradouro, voltou à Etapa 3 com logradouro editável, valor anterior e mensagem de erro
    expect(tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-dados")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type === "hidden")).toHaveLength(0);
    const inputLogradouro = tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type !== "hidden");
    expect(inputLogradouro).toHaveLength(1);
    expect(inputLogradouro[0].props.value).toBe("Rua Exemplo");
    expect(inputLogradouro[0].props["aria-invalid"]).toBe(true);
    expect(tela.texto()).toContain("Confira este campo.");

    tela.desmontar();
  });
});

describe("CadastroForm — rascunho e aviso LGPD (spec 020, T20-5)", () => {
  function stubSessao(inicial: Record<string, string> = {}) {
    const dados = new Map(Object.entries(inicial));
    const storage = {
      getItem: (k: string) => dados.get(k) ?? null,
      setItem: (k: string, v: string) => void dados.set(k, v),
      removeItem: (k: string) => void dados.delete(k),
    };
    vi.stubGlobal("sessionStorage", storage);
    return dados;
  }

  const lidoFicticio = (extra: Partial<RascunhoLido> = {}): RascunhoLido => ({
    etapa_concluida: 2,
    contato: {
      cnpj: "11222333000181",
      razao_social: "Corretora Ficticia Ltda",
      contato_nome: "Fulana de Teste",
      email: "contato@exemplo.com",
      telefone: "(27) 90000-0000",
      whatsapp: null,
    },
    dados: { seguradoras: ["excelsior"] },
    expira_em: "2026-12-11T12:00:00Z",
    ...extra,
  });

  const secao = (tela: ReturnType<typeof montar>, id: string) =>
    tela.buscarTodos((n) => n.type === "section" && n.props.id === id);

  it("mostra o aviso literal ao concluir a etapa 1; recusar segue sem criar rascunho e sem token", async () => {
    stubWindow();
    const sessao = stubSessao();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const criar = vi.spyOn(rascunho, "criar");
    const salvar = vi.spyOn(rascunho, "salvar");

    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /^Continuar$/);
    await flush();
    // sem contato não abre o aviso
    expect(tela.buscarTodos((n) => n.props["data-aviso-rascunho"] === "aberto")).toHaveLength(0);
    expect(tela.texto()).toContain("Informe o telefone ou o WhatsApp.");

    preencherContato(tela);
    clicarBotao(tela, /^Continuar$/);
    await flush();
    expect(tela.buscarTodos((n) => n.props["data-aviso-rascunho"] === "aberto")).toHaveLength(1);
    expect(tela.texto()).toContain(AVISO_RASCUNHO_TITULO);
    for (const p of AVISO_RASCUNHO_PARAGRAFOS) expect(tela.texto()).toContain(p);

    clicarBotao(tela, "Continuar sem salvar");
    await flush();
    expect(secao(tela, "etapa-seguradoras")).toHaveLength(1);
    expect(criar).not.toHaveBeenCalled();
    expect(salvar).not.toHaveBeenCalled();
    expect(sessao.size).toBe(0);
    expect(tela.texto()).not.toContain("Apagar meus dados salvos");
    tela.desmontar();
  });

  it("concordar cria o rascunho com Turnstile `rascunho`, guarda só o token e salva as etapas sem chave bancária", async () => {
    stubWindow();
    const sessao = stubSessao();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const criar = vi.spyOn(rascunho, "criar").mockResolvedValue({ token: "t".repeat(43) });
    const salvar = vi.spyOn(rascunho, "salvar").mockResolvedValue(undefined);
    const descartar = vi.spyOn(rascunho, "descartar").mockResolvedValue(undefined);

    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    preencherContato(tela);
    clicarBotao(tela, /^Continuar$/);
    await flush();
    clicarBotao(tela, "Concordo e continuar");
    await flush();

    expect(criar).toHaveBeenCalledTimes(1);
    const [dados, turnstile] = criar.mock.calls[0];
    expect(turnstile).toBe("tok-rascunho");
    expect(dados).toMatchObject({ cnpj: "11222333000181", contato_nome: "Fulana de Teste", email: "contato@exemplo.com" });
    expect([...sessao.values()]).toEqual(["t".repeat(43)]);
    expect(secao(tela, "etapa-seguradoras")).toHaveLength(1);
    expect(tela.texto()).toContain("Dados salvos até aqui.");

    const card = tela.buscarTodos((n) => n.props["data-seguradora-card"] === "excelsior")[0];
    (card.props.onClick as () => void)();
    clicarBotao(tela, /^Continuar$/);
    await flush();
    expect(salvar).toHaveBeenCalledWith("t".repeat(43), 2, { seguradoras: ["excelsior"] });

    preencherInput(tela, "razao_social", "Corretora Ficticia Ltda");
    clicarBotao(tela, /^Continuar$/);
    await flush();
    clicarBotao(tela, /^Continuar$/);
    await flush();
    expect(salvar.mock.calls.map((c) => c[1])).toEqual([2, 3, 4]);
    for (const [, , d] of salvar.mock.calls) {
      for (const proibida of ["banco_codigo", "agencia", "conta", "digito", "pix_tipo", "pix_chave", "pagamento"]) {
        expect(d).not.toHaveProperty(proibida);
      }
    }
    // etapa 5 nunca grava
    expect(secao(tela, "etapa-consentimento")).toHaveLength(1);
    expect(salvar).toHaveBeenCalledTimes(3);

    clicarBotao(tela, /Apagar meus dados salvos/);
    await flush();
    expect(descartar).toHaveBeenCalledWith("t".repeat(43));
    expect(sessao.size).toBe(0);
    expect(tela.texto()).toContain("Seus dados salvos foram apagados.");
    tela.desmontar();
  });

  it("falha de rede ao salvar não bloqueia; 422 token descarta o token e segue sem salvar", async () => {
    stubWindow();
    const sessao = stubSessao();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(rascunho, "criar").mockResolvedValue({ token: "t".repeat(43) });
    vi.spyOn(rascunho, "salvar").mockRejectedValueOnce(new ErroPublico(422, "token"));

    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    preencherContato(tela);
    clicarBotao(tela, /^Continuar$/);
    await flush();
    clicarBotao(tela, "Concordo e continuar");
    await flush();
    const card = tela.buscarTodos((n) => n.props["data-seguradora-card"] === "excelsior")[0];
    (card.props.onClick as () => void)();
    clicarBotao(tela, /^Continuar$/);
    await flush();
    expect(secao(tela, "etapa-dados")).toHaveLength(1);
    expect(tela.texto()).toContain("Não conseguimos salvar agora.");
    expect(sessao.size).toBe(0);
    tela.desmontar();
  });

  it("F5 relê o rascunho pelo token da sessão (sem Turnstile) e abre a etapa seguinte à concluída", async () => {
    stubWindow();
    stubSessao({ "cadastro.rascunho": "s".repeat(43) });
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    const ler = vi.spyOn(rascunho, "ler").mockResolvedValue(lidoFicticio());

    const tela = montar(<CadastroForm />);
    await flush();
    await flush();
    expect(ler).toHaveBeenCalledWith("s".repeat(43));
    expect(secao(tela, "etapa-dados")).toHaveLength(1);
    expect(tela.texto()).toContain("Apagar meus dados salvos");
    tela.desmontar();
  });

  it("/cadastro/continuar: token do fragmento, apaga o fragmento, liga endereço manual e avisa seguradora desativada", async () => {
    stubWindow();
    stubSessao();
    const replaceState = vi.fn();
    vi.stubGlobal("history", { replaceState });
    (window as unknown as { location: { hash: string } }).location.hash = "#" + "c".repeat(43);
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(rascunho, "ler").mockResolvedValue(
      lidoFicticio({
        etapa_concluida: 3,
        dados: { seguradoras: ["excelsior", "desativada"], cep: "29050000", logradouro: "Rua Exemplo", numero: "10" },
      }),
    );

    const tela = montar(<CadastroForm continuar />);
    await flush();
    await flush();
    expect(replaceState).toHaveBeenCalledWith(null, "", "/cadastro");
    expect(tela.texto()).toContain("A seguradora desativada não está mais disponível.");
    expect(secao(tela, "etapa-documentos")).toHaveLength(1);

    clicarBotao(tela, /Voltar/);
    await flush();
    const logradouro = tela.buscarTodos((n) => n.type === "input" && n.props.name === "logradouro" && n.props.type !== "hidden");
    expect(logradouro).toHaveLength(1);
    expect(logradouro[0].props.value).toBe("Rua Exemplo");
    tela.desmontar();
  });

  it("/cadastro/continuar sem seguradora ativa volta à etapa 2; token inválido mostra o link expirado", async () => {
    stubWindow();
    stubSessao();
    vi.stubGlobal("history", { replaceState: vi.fn() });
    (window as unknown as { location: { hash: string } }).location.hash = "#" + "c".repeat(43);
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(rascunho, "ler").mockResolvedValueOnce(lidoFicticio({ etapa_concluida: 4, dados: { seguradoras: ["desativada"] } }));
    const tela = montar(<CadastroForm continuar />);
    await flush();
    await flush();
    expect(secao(tela, "etapa-seguradoras")).toHaveLength(1);
    tela.desmontar();

    (window as unknown as { location: { hash: string } }).location.hash = "#" + "x".repeat(43);
    vi.spyOn(rascunho, "ler").mockRejectedValueOnce(new ErroPublico(422, "token"));
    const tela2 = montar(<CadastroForm continuar />);
    await flush();
    await flush();
    expect(tela2.texto()).toContain(LINK_EXPIRADO);
    tela2.desmontar();
  });
});

describe("CadastroForm — só SUSEP ativa se cadastra", () => {
  const consultaCom = (susep: "ok" | "ausente" | "falha", situacao: string | null) => ({
    receita: "ok" as const,
    razao_social: "Corretora Ficticia Ltda",
    endereco: null,
    susep,
    susep_codigo: null,
    susep_situacao: situacao,
  });
  const botaoContinuar = (tela: ReturnType<typeof montar>) =>
    tela.buscarTodos((n) => n.type === "button" && n.dom.textContent.trim() === "Continuar")[0];
  const naEtapaCnpj = (tela: ReturnType<typeof montar>) =>
    tela.buscarTodos((n) => n.type === "section" && n.props.id === "etapa-cnpj").length === 1;

  it.each([
    [consultaCom("ok", "CANCELADO"), "A SUSEP deste CNPJ está cancelado. Só corretores com SUSEP ativa podem se cadastrar."],
    [consultaCom("ausente", null), "Não encontramos registro ativo na SUSEP para este CNPJ"],
  ])("SUSEP inativa ou sem registro: mensagem e Continuar desabilitado", async (consulta, mensagem) => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce(consulta);
    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();
    expect(tela.texto()).toContain(mensagem);
    expect(botaoContinuar(tela).props.disabled).toBe(true);
    // nem pelo Enter (submit do formulário) passa da etapa 1
    preencherContato(tela);
    (botaoContinuar(tela).props.onClick as () => void)();
    await flush();
    expect(naEtapaCnpj(tela)).toBe(true);
    expect(tela.texto()).not.toContain("Continuar sem salvar");
    tela.desmontar();
  });

  it("SUSEP fora do ar não bloqueia", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce(consultaCom("falha", null));
    const tela = montar(<CadastroForm />);
    await flush();
    preencherInput(tela, "cnpj", CNPJ_FICTICIO);
    clicarBotao(tela, /Buscar dados do CNPJ/i);
    await flush();
    expect(botaoContinuar(tela).props.disabled).toBe(false);
    await concluirEtapa1SemSalvar(tela);
    expect(naEtapaCnpj(tela)).toBe(false);
    tela.desmontar();
  });

  it("envio recusado pelo servidor (susep_inativa) volta à etapa 1 com a mensagem e trava o Continuar", async () => {
    stubWindow();
    vi.spyOn(publico, "requisitos").mockResolvedValue(catalogoFicticio);
    vi.spyOn(publico, "cnpj").mockResolvedValueOnce({
      ...consultaCom("ok", "ATIVO"),
      endereco: {
        cep: "29050000", logradouro: "Rua Exemplo", numero: "100", complemento: null,
        bairro: "Centro", municipio: "Vitoria", uf: "ES",
      },
    });
    vi.spyOn(publico, "criarPedido").mockRejectedValueOnce(new ErroPublico(422, "cnpj", "susep_inativa", "SUSPENSO"));
    const FormDataOriginal = FormData;
    vi.stubGlobal(
      "FormData",
      class extends FormDataOriginal {
        constructor(root?: HTMLFormElement) {
          super();
          if (root) {
            for (const [k, v] of Object.entries({
              razao_social: "Corretora Ficticia Ltda", email: "cadastro@exemplo.com", cep: "29050000",
              logradouro: "Rua Exemplo", numero: "100", bairro: "Centro", cidade: "Vitoria", uf: "ES",
              pagamento: "conta", banco_codigo: "341", agencia: "1234", conta: "56789", digito: "0",
            })) this.append(k, v);
          }
        }
      },
    );
    const tela = montar(<CadastroForm />);
    await flush();
    await irAteEtapaDados(tela, { consultarCnpj: true });
    clicarBotao(tela, /Continuar/i);
    await flush();
    clicarBotao(tela, /Continuar/i);
    await flush();
    preencherInput(tela, "banco_codigo", "341");
    preencherInput(tela, "agencia", "1234");
    preencherInput(tela, "conta", "56789");
    preencherInput(tela, "digito", "0");
    for (const cb of tela.buscarTodos((n) => n.type === "input" && n.props.type === "checkbox")) {
      (cb.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    }
    await flush();
    const formEl = tela.buscarTodos((n) => n.type === "form")[0];
    await (formEl.props.onSubmit as (e: { preventDefault: () => void; currentTarget: HTMLFormElement }) => Promise<void>)({
      preventDefault: vi.fn(),
      currentTarget: { querySelectorAll: () => [] } as unknown as HTMLFormElement,
    });
    await flush();
    expect(publico.criarPedido).toHaveBeenCalledTimes(1);
    expect(naEtapaCnpj(tela)).toBe(true);
    expect(tela.texto()).toContain("A SUSEP deste CNPJ está suspenso.");
    expect(botaoContinuar(tela).props.disabled).toBe(true);
    tela.desmontar();
  });
});
