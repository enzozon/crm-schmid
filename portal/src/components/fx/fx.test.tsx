import type { ReactElement, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  CONSULTA_MOVIMENTO_REDUZIDO,
  CONSULTA_PONTEIRO_FINO,
} from "./usar-movimento";

type HookState =
  | { kind: "state"; value: unknown }
  | { kind: "ref"; current: unknown }
  | { kind: "effect"; deps: readonly unknown[] | undefined; cleanup?: () => void }
  | { kind: "sync"; subscribe: (cb: () => void) => () => void; cleanup?: () => void };

type PendingEffect = { hook: Extract<HookState, { kind: "effect" }>; fn: () => void | (() => void) };

type FakeDomElement = {
  listeners: Map<string, Set<(evento: unknown) => void>>;
  addEventListener: (tipo: string, fn: (evento: unknown) => void) => void;
  removeEventListener: (tipo: string, fn: (evento: unknown) => void) => void;
  dispatchEvent: (evento: { type: string; relatedTarget?: unknown }) => void;
  contains: (alvo: unknown) => boolean;
  textContent: string;
  dataset: Record<string, string>;
  getBoundingClientRect?: () => { top: number; bottom: number };
};

type MountedNode =
  | { kind: "text"; text: string }
  | {
      kind: "host";
      type: string;
      key: string | null;
      props: Record<string, unknown>;
      children: MountedNode[];
      dom: FakeDomElement;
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
  pendingEffects: [] as PendingEffect[],
  rerender: () => {},
};

function depsIguais(a: readonly unknown[] | undefined, b: readonly unknown[] | undefined) {
  if (!a || !b || a.length !== b.length) return false;
  return a.every((v, i) => Object.is(v, b[i]));
}

let proximoRectFake: (() => { top: number; bottom: number }) | undefined;

function criarFakeDom(): FakeDomElement {
  const listeners = new Map<string, Set<(evento: unknown) => void>>();
  const dom: FakeDomElement = {
    listeners,
    textContent: "",
    dataset: {},
    getBoundingClientRect: proximoRectFake,
    addEventListener(tipo, fn) {
      const conjunto = listeners.get(tipo) ?? new Set();
      conjunto.add(fn);
      listeners.set(tipo, conjunto);
    },
    removeEventListener(tipo, fn) {
      listeners.get(tipo)?.delete(fn);
    },
    dispatchEvent(evento) {
      for (const fn of listeners.get(evento.type) ?? []) {
        fn(evento);
      }
    },
    contains(alvo) {
      return alvo === dom;
    },
  };
  return dom;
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
      subscribe: (onStoreChange: () => void) => () => void,
      getSnapshot: () => T,
    ) => {
      const comp = runtime.currentComp!;
      const idx = runtime.hookIndex++;
      const prev = comp.hooks[idx] as Extract<HookState, { kind: "sync" }> | undefined;
      if (!prev || prev.subscribe !== subscribe) {
        prev?.cleanup?.();
        const cleanup = subscribe(() => runtime.rerender());
        comp.hooks[idx] = { kind: "sync", subscribe, cleanup };
      }
      return getSnapshot();
    },
  };
});

vi.mock("motion/react", () => {
  const criarTag = (tag: string) => {
    const Comp = ({ children, ...props }: Record<string, unknown>) => {
      const Elemento = tag as "div";
      return <Elemento {...props}>{children as ReactNode}</Elemento>;
    };
    return Comp;
  };
  const criarMotionValue = (inicial: number) => {
    let valor = inicial;
    return {
      get: () => valor,
      set: (proximo: number) => {
        valor = proximo;
      },
    };
  };
  const tags = {
    div: criarTag("div"),
    section: criarTag("section"),
    article: criarTag("article"),
    li: criarTag("li"),
  };
  return {
    motion: tags,
    m: tags,
    LazyMotion: ({ children }: { children: ReactNode }) => <>{children}</>,
    domAnimation: {},
    useMotionValue: (inicial: number) => criarMotionValue(inicial),
    useSpring: (fonte: unknown) => fonte,
  };
});

vi.mock("@/lib/utils", async () => import("../../lib/utils"));

const { usarMovimento } = await import("./usar-movimento");
const { Marquee } = await import("./marquee");
const { SpotlightCard } = await import("./spotlight-card");
const { BorderBeam } = await import("./border-beam");
const { Bento } = await import("./bento");
const { Contador } = await import("./contador");
const { Revelar } = await import("./revelar");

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
  const resultado = nextList.map((el, idx): MountedNode => {
    if (typeof el === "string" || typeof el === "number") {
      return { kind: "text", text: String(el) };
    }
    const key = el.key ?? null;
    const candidato = prevList[idx];
    let prev: MountedNode | undefined;
    if (candidato && candidato.kind !== "text" && candidato.key === key && candidato.type === el.type && !usados.has(idx)) {
      usados.add(idx);
      prev = candidato;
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
      dom: criarFakeDom(),
    };
    node.props = props;
    const refProp = props.ref as { current: unknown } | ((inst: unknown) => void) | undefined;
    if (typeof refProp === "function") {
      refProp(node.dom);
    } else if (refProp && typeof refProp === "object") {
      refProp.current = node.dom;
    }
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

  const prevChildren = prev && prev.kind === "group" ? prev.children : [];
  return { kind: "group", type, key, children: reconciliarLista(prevChildren, props.children as ReactNode) };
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

  const texto = (nodes: MountedNode[] = raiz): string =>
    nodes.map((n) => (n.kind === "text" ? n.text : texto(n.children))).join("");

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

function stubMatchMedia(mapa: Partial<Record<string, boolean>>) {
  const ouvintes = new Map<string, Set<(e: { matches: boolean }) => void>>();
  const estado = new Map<string, boolean>(Object.entries(mapa).map(([k, v]) => [k, Boolean(v)]));

  const matchMedia = vi.fn((consulta: string) => ({
    media: consulta,
    get matches() {
      return estado.get(consulta) ?? false;
    },
    addEventListener: (_tipo: string, fn: (e: { matches: boolean }) => void) => {
      const conjunto = ouvintes.get(consulta) ?? new Set();
      conjunto.add(fn);
      ouvintes.set(consulta, conjunto);
    },
    removeEventListener: (_tipo: string, fn: (e: { matches: boolean }) => void) => {
      ouvintes.get(consulta)?.delete(fn);
    },
  }));

  const requestAnimationFrame = vi.fn(() => 1);
  const cancelAnimationFrame = vi.fn();

  vi.stubGlobal("window", {
    innerHeight: 900,
    matchMedia,
    requestAnimationFrame,
    cancelAnimationFrame,
  });

  return {
    matchMedia,
    requestAnimationFrame,
    alterar(consulta: string, matches: boolean) {
      estado.set(consulta, matches);
      for (const fn of ouvintes.get(consulta) ?? []) {
        fn({ matches });
      }
    },
  };
}

afterEach(() => {
  proximoRectFake = undefined;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("usarMovimento", () => {
  it("lê prefers-reduced-motion e pointer: fine e reage a mudanças", () => {
    const media = stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: true,
      [CONSULTA_PONTEIRO_FINO]: false,
    });

    function Sonda() {
      const { reduzido, ponteiroFino } = usarMovimento();
      return (
        <div data-reduzido={String(reduzido)} data-ponteiro={String(ponteiroFino)}>
          {`${reduzido}:${ponteiroFino}`}
        </div>
      );
    }

    const tela = montar(<Sonda />);
    expect(tela.texto()).toBe("true:false");

    media.alterar(CONSULTA_MOVIMENTO_REDUZIDO, false);
    media.alterar(CONSULTA_PONTEIRO_FINO, true);
    expect(tela.texto()).toBe("false:true");

    tela.desmontar();
  });
});

describe("Contador", () => {
  it("com movimento reduzido mostra 650+ imediatamente sem animar", () => {
    const { requestAnimationFrame } = stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: true,
    });

    const tela = montar(<Contador ate={650} sufixo="+" />);
    expect(tela.texto()).toBe("650+");
    expect(requestAnimationFrame).not.toHaveBeenCalled();

    const span = tela.buscarTodos((n) => n.type === "span")[0];
    expect(span.props["data-contador"]).toBe("estatico");
    expect(span.props["aria-label"]).toBe("650+");

    tela.desmontar();
  });
});

describe("Revelar", () => {
  it("com movimento reduzido não deixa opacidade 0", () => {
    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: true });

    const tela = montar(
      <Revelar>
        <h2>Título visível</h2>
      </Revelar>,
    );

    const caixa = tela.buscarTodos((n) => n.props["data-revelar"] !== undefined)[0];
    expect(caixa).toBeDefined();
    expect(caixa.props["data-revelar"]).toBe("reduzido");
    expect(caixa.props.initial).toBeUndefined();
    expect(tela.texto()).toBe("Título visível");

    tela.desmontar();
  });

  it("não emite opacity: 0 no render inicial e só oculta no cliente itens abaixo da dobra até intersectar", () => {
    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: false });

    const callbacks: Array<
      (entradas: { isIntersecting: boolean; boundingClientRect: { top: number } }[]) => void
    > = [];
    const disconnect = vi.fn();
    class FakeIntersectionObserver {
      constructor(
        cb: (entradas: { isIntersecting: boolean; boundingClientRect: { top: number } }[]) => void,
      ) {
        callbacks.push(cb);
      }
      observe() {}
      disconnect() {
        disconnect();
      }
    }
    vi.stubGlobal("IntersectionObserver", FakeIntersectionObserver);
    proximoRectFake = () => ({ top: 1400, bottom: 1600 });

    const tela = montar(
      <Revelar atraso={0.06} duracao={0.4} deslocamento={20}>
        <p>Bloco animado</p>
      </Revelar>,
    );

    const caixa = tela.buscarTodos((n) => n.props["data-revelar"] !== undefined)[0];
    expect(caixa.props["data-revelar"]).toBe("animado");
    const estilo = caixa.props.style as Record<string, string>;
    expect(estilo.opacity).toBeUndefined();
    expect(estilo["--fx-revelar-atraso"]).toBe("0.06s");
    expect(estilo["--fx-revelar-duracao"]).toBe("0.4s");
    expect(estilo["--fx-revelar-deslocamento"]).toBe("20px");
    expect(caixa.dom.dataset.revelarEstado).toBe("aguardando");
    expect(tela.texto()).toBe("Bloco animado");

    expect(callbacks).toHaveLength(1);
    callbacks[0]([{ isIntersecting: true, boundingClientRect: { top: 400 } }]);
    expect(caixa.dom.dataset.revelarEstado).toBe("revelado");
    expect(disconnect).toHaveBeenCalledTimes(1);

    tela.desmontar();
  });

  it("mantém visível sem flash quando o elemento já está acima da dobra inicial", () => {
    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: false });

    const observe = vi.fn();
    class FakeIntersectionObserver {
      observe() {
        observe();
      }
      disconnect() {}
    }
    vi.stubGlobal("IntersectionObserver", FakeIntersectionObserver);

    // Elemento já acima/dentro da dobra inicial (top = 120 < innerHeight = 900)
    proximoRectFake = () => ({ top: 120, bottom: 260 });
    const tela = montar(
      <Revelar>
        <p>Acima da dobra</p>
      </Revelar>,
    );
    const caixa = tela.buscarTodos((n) => n.props["data-revelar"] !== undefined)[0];
    expect(caixa.props["data-revelar"]).toBe("animado");
    expect((caixa.props.style as Record<string, string>).opacity).toBeUndefined();
    expect(caixa.dom.dataset.revelarEstado).toBeUndefined();
    expect(observe).not.toHaveBeenCalled();

    tela.desmontar();
  });
});

describe("Marquee", () => {
  const itens = [
    { id: "bradesco", nome: "Bradesco Seguros", conteudo: <span>Bradesco</span> },
    { id: "zurich", nome: "Zurich", conteudo: <span>Zurich</span> },
  ];

  it("pausa no focusin e retoma ao perder foco fora do contêiner", () => {
    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: false,
      [CONSULTA_PONTEIRO_FINO]: true,
    });

    const tela = montar(<Marquee itens={itens} velocidade={40} pausarNoHover />);
    const regiao = tela.buscarTodos((n) => n.props.role === "region")[0];
    expect(regiao.props["data-pausado"]).toBe("false");

    regiao.dom.dispatchEvent({ type: "focusin" });
    const regiaoPausada = tela.buscarTodos((n) => n.props.role === "region")[0];
    expect(regiaoPausada.props["data-pausado"]).toBe("true");

    const trilha = tela.buscarTodos((n) => n.props.className === "fx-marquee-trilha")[0];
    expect((trilha.props.style as Record<string, string>).animationPlayState).toBe("paused");

    regiao.dom.dispatchEvent({ type: "focusout", relatedTarget: null });
    const regiaoRetomada = tela.buscarTodos((n) => n.props.role === "region")[0];
    expect(regiaoRetomada.props["data-pausado"]).toBe("false");

    tela.desmontar();
  });

  it("renderiza cada item como button com nome acessível e dispara onSelecionar", () => {
    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: false,
      [CONSULTA_PONTEIRO_FINO]: true,
    });

    const aoSelecionar = vi.fn();
    const tela = montar(<Marquee itens={itens} onSelecionar={aoSelecionar} />);

    const botoes = tela.buscarTodos((n) => n.type === "button");
    expect(botoes.length).toBeGreaterThanOrEqual(itens.length);
    for (const botao of botoes) {
      expect(typeof botao.props["aria-label"]).toBe("string");
      expect((botao.props["aria-label"] as string).length).toBeGreaterThan(0);
    }

    const focaveis = botoes.filter((b) => b.props.tabIndex !== -1);
    expect(focaveis).toHaveLength(itens.length);
    expect(focaveis.map((b) => b.props["aria-label"])).toEqual(["Bradesco Seguros", "Zurich"]);

    (focaveis[0].props.onClick as () => void)();
    expect(aoSelecionar).toHaveBeenCalledWith("bradesco");

    tela.desmontar();
  });

  it("em movimento reduzido renderiza lista estática sem duplicação", () => {
    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: true });

    const tela = montar(<Marquee itens={itens} />);
    const regiao = tela.buscarTodos((n) => n.props.role === "region")[0];
    expect(regiao.props["data-marquee"]).toBe("estatico");
    expect(regiao.props["data-pausado"]).toBe("true");
    expect(tela.buscarTodos((n) => n.type === "button")).toHaveLength(itens.length);

    tela.desmontar();
  });
});

describe("SpotlightCard", () => {
  it("ativa o halo somente quando ponteiroFino é verdadeiro e movimento não é reduzido", () => {
    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: false,
      [CONSULTA_PONTEIRO_FINO]: true,
    });
    const comMouse = montar(<SpotlightCard>Conteúdo</SpotlightCard>);
    expect(comMouse.buscarTodos((n) => n.props["data-spotlight"] === "ativo")).toHaveLength(1);
    expect(comMouse.buscarTodos((n) => n.props["data-spotlight-halo"] === "true")).toHaveLength(1);
    comMouse.desmontar();

    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: false,
      [CONSULTA_PONTEIRO_FINO]: false,
    });
    const toque = montar(<SpotlightCard>Conteúdo</SpotlightCard>);
    expect(toque.buscarTodos((n) => n.props["data-spotlight"] === "inativo")).toHaveLength(1);
    expect(toque.buscarTodos((n) => n.props["data-spotlight-halo"] === "true")).toHaveLength(0);
    toque.desmontar();

    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: true,
      [CONSULTA_PONTEIRO_FINO]: true,
    });
    const reduzido = montar(<SpotlightCard>Conteúdo</SpotlightCard>);
    expect(reduzido.buscarTodos((n) => n.props["data-spotlight"] === "inativo")).toHaveLength(1);
    expect(reduzido.buscarTodos((n) => n.props["data-spotlight-halo"] === "true")).toHaveLength(0);
    reduzido.desmontar();
  });
});

describe("BorderBeam", () => {
  it("não renderiza quando inativo e usa borda estática em movimento reduzido", () => {
    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: false });
    const desligado = montar(<BorderBeam ativo={false} />);
    expect(desligado.buscarTodos((n) => n.props["data-beam"] !== undefined)).toHaveLength(0);
    desligado.desmontar();

    const ativo = montar(<BorderBeam ativo />);
    expect(ativo.buscarTodos((n) => n.props["data-beam"] === "ativo")).toHaveLength(1);
    ativo.desmontar();

    stubMatchMedia({ [CONSULTA_MOVIMENTO_REDUZIDO]: true });
    const estatico = montar(<BorderBeam ativo />);
    expect(estatico.buscarTodos((n) => n.props["data-beam"] === "estatico")).toHaveLength(1);
    estatico.desmontar();
  });
});

describe("Bento", () => {
  it("compõe grade Bento com Bento.Item, selo e BorderBeam opcional", () => {
    stubMatchMedia({
      [CONSULTA_MOVIMENTO_REDUZIDO]: false,
      [CONSULTA_PONTEIRO_FINO]: true,
    });

    const tela = montar(
      <Bento>
        <Bento.Item colunas={3} destaque selo="Ilustrativo" titulo="Acesso amplo" descricao="14 seguradoras">
          <span>Detalhe</span>
        </Bento.Item>
      </Bento>,
    );

    expect(tela.buscarTodos((n) => n.props["data-bento"] === "grade")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.props["data-bento"] === "item")).toHaveLength(1);
    expect(tela.buscarTodos((n) => n.props["data-beam"] === "ativo")).toHaveLength(1);
    expect(tela.texto()).toContain("Ilustrativo");
    expect(tela.texto()).toContain("Acesso amplo");
    expect(tela.texto()).toContain("14 seguradoras");

    tela.desmontar();
  });
});
