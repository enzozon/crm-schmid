import { Vector3, type Object3D, type PerspectiveCamera, type Scene } from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ROBOS, type NomeRobo } from './api';
import { criarCena, VISUAL, type OpcoesCena, type Pose } from './cena3d';
import { disposicaoEstudio } from './robosUtils';

// Cena real do three com renderizador falso: o jsdom não tem WebGL.
const r = vi.hoisted(() => ({
  desenhos: 0,
  cena: null as unknown,
  camera: null as unknown,
  dispose: vi.fn(),
  perder: vi.fn(),
  mapas: vi.fn(),
  falharMapa: false,
}));

vi.mock('three', async (original) => {
  const THREE = await original<typeof import('three')>();
  class WebGLRenderer {
    domElement = document.createElement('canvas');
    shadowMap = {};
    setPixelRatio() {}
    setSize() {}
    render(cena: { updateMatrixWorld: () => void }, camera: unknown) {
      cena.updateMatrixWorld();
      r.desenhos += 1;
      r.cena = cena;
      r.camera = camera;
    }
    dispose = r.dispose;
    forceContextLoss = r.perder;
  }
  class PMREMGenerator {
    fromScene() {
      if (r.falharMapa) throw new Error('sem memória');
      return { texture: new THREE.Texture(), dispose: r.mapas };
    }
    dispose() {}
  }
  return { ...THREE, WebGLRenderer, PMREMGenerator };
});

let quadros: Map<number, FrameRequestCallback>;
let agora: number;
let oculto: boolean;
let alvo: HTMLElement;

function avancar(n: number) {
  for (let i = 0; i < n; i += 1) {
    agora += 16;
    const atuais = [...quadros.values()];
    quadros.clear();
    atuais.forEach((f) => f(agora));
  }
}

const poses = (extra: Partial<Record<NomeRobo, Pose>> = {}) =>
  ({ ...Object.fromEntries(ROBOS.map((robo) => [robo, 'ativo'])), ...extra }) as Record<NomeRobo, Pose>;

function criar(extra: Partial<OpcoesCena> = {}) {
  return criarCena(alvo, {
    calmo: false,
    aoClicar: vi.fn(),
    aoPosicionar: vi.fn(),
    aoFalhar: vi.fn(),
    ...extra,
  });
}

/** Posição, giro e escala de todas as peças do robô, para saber se ele se mexeu. */
function retrato(robo: NomeRobo): string {
  const grupo = (r.cena as Scene).getObjectByName(robo) as Object3D;
  const partes: string[] = [];
  grupo.traverse((o) => {
    partes.push([...o.position.toArray(), o.rotation.x, o.rotation.y, o.rotation.z, o.scale.y].map((n) => n.toFixed(4)).join());
  });
  return partes.join('|');
}

beforeEach(() => {
  quadros = new Map();
  agora = 0;
  oculto = false;
  r.desenhos = 0;
  r.falharMapa = false;
  vi.clearAllMocks();
  let id = 0;
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => {
    id += 1;
    quadros.set(id, f);
    return id;
  });
  vi.stubGlobal('cancelAnimationFrame', (n: number) => quadros.delete(n));
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    disconnect() {}
  });
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => oculto);
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  alvo = document.createElement('div');
  Object.defineProperties(alvo, { clientWidth: { value: 1100 }, clientHeight: { value: 600 } });
  document.body.append(alvo);
});

afterEach(() => {
  alvo.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('cena3d', () => {
  it('só o robô com execução rodando trabalha; parado, pausado e sem dados ficam imóveis', () => {
    const cena = criar();
    cena.atualizar(poses({ excelsior: 'trabalhando', suhai: 'parado', mapfre: 'pausado', bradesco: 'sem_dados' }));
    avancar(600);
    const antes = ROBOS.map(retrato);
    avancar(20);
    const mudou = Object.fromEntries(ROBOS.map((robo, i) => [robo, retrato(robo) !== antes[i]]));
    expect(mudou).toMatchObject({ excelsior: true, suhai: false, mapfre: false, bradesco: false });
    const mesa = (robo: NomeRobo) =>
      (r.cena as Scene).getObjectByName(robo)!.getObjectByName('mesa')!.visible;
    expect(ROBOS.filter(mesa)).toEqual(['excelsior']);
    cena.descartar();
  });

  it('na fila tem gesto próprio e, com movimento reduzido, fica imóvel', () => {
    const cena = criar();
    cena.atualizar(poses({ suhai: 'na_fila', mapfre: 'parado' }));
    avancar(600);
    const antes = retrato('suhai');
    avancar(20);
    expect(retrato('suhai')).not.toBe(antes);
    cena.descartar();

    const calma = criar({ calmo: true });
    calma.atualizar(poses({ suhai: 'na_fila', mapfre: 'parado' }));
    avancar(600);
    const imovel = retrato('suhai');
    avancar(20);
    expect(retrato('suhai')).toBe(imovel);
    calma.descartar();
  });

  it('aba escondida para a animação e voltar retoma', () => {
    const cena = criar();
    cena.atualizar(poses());
    avancar(3);
    oculto = true;
    document.dispatchEvent(new Event('visibilitychange'));
    const parado = r.desenhos;
    avancar(10);
    expect(r.desenhos).toBe(parado);
    oculto = false;
    document.dispatchEvent(new Event('visibilitychange'));
    avancar(3);
    expect(r.desenhos).toBe(parado + 3);
    cena.descartar();
  });

  it('movimento reduzido: sem laço de animação e a câmera pula direto para o robô', () => {
    const cena = criar({ calmo: true });
    cena.atualizar(poses({ excelsior: 'trabalhando' }));
    expect(quadros.size).toBe(0);
    const camera = r.camera as PerspectiveCamera;
    const longe = camera.position.z;
    cena.focar('suhai');
    expect(camera.position.z).toBeLessThan(longe);
    const visivel = (robo: NomeRobo) => (r.cena as Scene).getObjectByName(robo)!.visible;
    expect(visivel('bradesco_cadastro')).toBe(true);
    cena.focar('canario');
    expect([visivel('canario'), visivel('bradesco_cadastro')]).toEqual([true, false]);
    cena.focar('suhai');
    expect(visivel('bradesco_cadastro')).toBe(true);
    const parada = camera.position.toArray();
    cena.atualizar(poses({ excelsior: 'trabalhando' }));
    expect(camera.position.toArray()).toEqual(parada);
    expect(quadros.size).toBe(0);
    cena.descartar();
  });

  it('descartar libera contexto, geometrias, materiais e ouvintes', () => {
    const cena = criar();
    cena.atualizar(poses());
    avancar(2);
    const soltos: string[] = [];
    let total = 0;
    (r.cena as Scene).traverse((o) => {
      const { geometry, material } = o as Partial<import('three').Mesh>;
      for (const recurso of [geometry, material]) {
        if (!recurso || Array.isArray(recurso)) continue;
        total += 1;
        soltos.push(recurso.uuid);
        recurso.addEventListener('dispose', () => {
          const i = soltos.indexOf(recurso.uuid);
          if (i >= 0) soltos.splice(i, 1);
        });
      }
    });
    expect(total).toBeGreaterThan(50);
    cena.descartar();
    expect(soltos).toEqual([]);
    expect(r.dispose).toHaveBeenCalledTimes(1);
    expect(r.perder).toHaveBeenCalledTimes(1);
    expect(r.mapas).toHaveBeenCalled();
    expect(alvo.querySelector('canvas')).toBeNull();
    const antes = r.desenhos;
    avancar(5);
    document.dispatchEvent(new Event('visibilitychange'));
    avancar(5);
    expect(r.desenhos).toBe(antes);
  });

  it('perder o contexto WebGL avisa a página', () => {
    const aoFalhar = vi.fn();
    const cena = criar({ aoFalhar });
    alvo.querySelector('canvas')!.dispatchEvent(new Event('webglcontextlost'));
    expect(aoFalhar).toHaveBeenCalledTimes(1);
    cena.descartar();
  });
  describe('quantidade de robôs (#354)', () => {
    const NOMES = ['excelsior', 'suhai', 'bradesco_cadastro', 'mapfre', 'zurich', 'youse'] as NomeRobo[];

    it.each([4, 5, 6])('com %i seguradoras ninguém fica fora do quadro e a etiqueta cabe', (n) => {
      const seguradoras = NOMES.slice(0, n);
      const pontos = new Map<string, number>();
      const cena = criar({ seguradoras, aoPosicionar: (robo, x) => pontos.set(robo, x) });
      cena.atualizar(poses());
      const camera = r.camera as PerspectiveCamera;
      const { largura, sobreCena } = disposicaoEstudio(n);
      expect(sobreCena).toBe(n < 6);
      for (const robo of seguradoras) {
        const grupo = (r.cena as Scene).getObjectByName(robo)!;
        for (const lado of [-1.15, 1.15]) {
          const ponto = grupo.position.clone().add(new Vector3(lado, 0, 0)).project(camera);
          expect(Math.abs(ponto.x), `${robo} ${lado}`).toBeLessThanOrEqual(1);
        }
        if (sobreCena) {
          const x = pontos.get(robo)!;
          expect(x - (largura * 1100) / 2, robo).toBeGreaterThanOrEqual(0);
          expect(x + (largura * 1100) / 2, robo).toBeLessThanOrEqual(1100);
        }
      }
      const xs = seguradoras.map((robo) => pontos.get(robo)!);
      expect(xs).toEqual([...xs].sort((a, b) => a - b));
      if (sobreCena) {
        xs.slice(1).forEach((x, i) => expect(x - xs[i]!).toBeGreaterThan(largura * 1100));
      }
      cena.descartar();
    });

    it('robô sem visual cadastrado usa o padrão; zurich e youse já têm cor própria', () => {
      const cena = criar({ seguradoras: ['excelsior', 'sem_visual' as NomeRobo] });
      cena.atualizar(poses());
      expect((r.cena as Scene).getObjectByName('sem_visual')).toBeDefined();
      cena.descartar();
      const cores = ['excelsior', 'suhai', 'bradesco_cadastro', 'mapfre', 'zurich', 'youse'].map((n) => VISUAL[n]?.cor);
      expect(cores.every(Boolean)).toBe(true);
      expect(new Set(cores).size).toBe(6);
    });
  });

  it('o clique ignora tanto o robô quanto a peça escondida', async () => {
    const THREE = await import('three');
    const aoClicar = vi.fn();
    const cena = criar({ calmo: true, seguradoras: ['excelsior'], aoClicar });
    cena.focar('canario'); // a fila da frente some
    const peca = (robo: string) => {
      let malha: Object3D | undefined;
      (r.cena as Scene).getObjectByName(robo)!.traverse((o) => (malha ??= (o as { isMesh?: boolean }).isMesh ? o : undefined));
      return malha as Object3D;
    };
    expect((r.cena as Scene).getObjectByName('excelsior')!.visible).toBe(false);
    // O Raycaster do three ignora `visible`: o robô escondido vem na frente do canário na lista de acertos.
    vi.spyOn(THREE.Raycaster.prototype, 'intersectObjects').mockReturnValue([
      { object: peca('excelsior') },
      { object: peca('canario') },
    ] as never);
    alvo.querySelector('canvas')!.dispatchEvent(new MouseEvent('click', { clientX: 10, clientY: 10 }));
    expect(aoClicar).toHaveBeenLastCalledWith('canario');
    peca('canario').visible = false;
    alvo.querySelector('canvas')!.dispatchEvent(new MouseEvent('click', { clientX: 10, clientY: 10 }));
    expect(aoClicar).toHaveBeenLastCalledWith(null);
    cena.descartar();
  });

  it('erro depois de criar o renderizador descarta o contexto', () => {
    r.falharMapa = true;
    expect(() => criar()).toThrow('sem memória');
    expect(r.dispose).toHaveBeenCalledTimes(1);
    expect(r.perder).toHaveBeenCalledTimes(1);
    expect(alvo.querySelector('canvas')).toBeNull();
  });
});
