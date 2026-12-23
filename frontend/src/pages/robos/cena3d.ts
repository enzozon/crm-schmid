import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { ROTINAS, SEGURADORAS } from './api';
import { disposicaoEstudio } from './robosUtils';

// Desenho do Estúdio (spec 037). Só este arquivo importa o three; a página o carrega com import().

export type Pose = 'ativo' | 'trabalhando' | 'na_fila' | 'concluiu' | 'erro' | 'parado' | 'pausado' | 'sem_dados';

export interface OpcoesCena {
  /** Robôs da fila da frente; por padrão, SEGURADORAS. */
  seguradoras?: readonly string[];
  /** Robôs do palco de trás; por padrão, ROTINAS. Vazio esconde o palco. */
  rotinas?: readonly string[];
  /** Movimento reduzido: só desenha quando algo muda e a câmera não viaja. */
  calmo: boolean;
  aoClicar: (robo: string | null) => void;
  /** Ponto da tela onde fica a etiqueta do robô, em px a partir do canto do desenho. */
  aoPosicionar: (robo: string, x: number, y: number) => void;
  aoFalhar: () => void;
}

export interface CenaRobos {
  atualizar: (poses: Record<string, Pose>) => void;
  focar: (robo: string | null) => void;
  descartar: () => void;
}

type Enfeite = 'antena' | 'duas_antenas' | 'fones' | 'crista';

/** As cores das seguradoras são as mesmas de .robo-cor-* em robos.css. */
type Visual = { cor: string; sigla: string; enfeite: Enfeite };
const PADRAO: Visual = { cor: '#7c8796', sigla: '•', enfeite: 'antena' };
export const VISUAL: Record<string, Visual> = {
  excelsior: { cor: '#2f6fe0', sigla: 'EXC', enfeite: 'antena' },
  suhai: { cor: '#e8590c', sigla: 'SUH', enfeite: 'duas_antenas' },
  bradesco_cadastro: { cor: '#c2183f', sigla: 'BRA', enfeite: 'fones' },
  mapfre: { cor: '#0f8a7e', sigla: 'MAP', enfeite: 'crista' },
  bradesco: { cor: '#7c8796', sigla: '↓', enfeite: 'antena' },
  canario: { cor: '#7c8796', sigla: '✓', enfeite: 'duas_antenas' },
  backup: { cor: '#7c8796', sigla: '≡', enfeite: 'fones' },
  metlife: { cor: '#239de0', sigla: 'MET', enfeite: 'antena' },
  zurich: { cor: '#1b3a8c', sigla: 'ZUR', enfeite: 'duas_antenas' },
  // Pronto para a próxima seguradora (ainda fora de SEGURADORAS).
  youse: { cor: '#7e3fd0', sigla: 'YOU', enfeite: 'crista' },
  coleta_justos: { cor: '#5b6b00', sigla: 'JUS', enfeite: 'antena' },
  leitura_youse: { cor: '#7e3fd0', sigla: 'YOU', enfeite: 'crista' },
  leitura_suhai: { cor: '#e8590c', sigla: 'SUH', enfeite: 'duas_antenas' },
  leitura_justos: { cor: '#5b6b00', sigla: 'JUS', enfeite: 'antena' },
  leitura_ezze: { cor: '#b0368c', sigla: 'EZZ', enfeite: 'fones' },
  leitura_zurich: { cor: '#1b3a8c', sigla: 'ZUR', enfeite: 'duas_antenas' },
  leitura_mapfre: { cor: '#0f8a7e', sigla: 'MAP', enfeite: 'crista' },
};

const LUZ: Record<Pose, number> = {
  ativo: 0x18a058,
  trabalhando: 0x2f80ff,
  na_fila: 0xa06bff,
  concluiu: 0x3df08c,
  erro: 0xe0352b,
  parado: 0xe0352b,
  pausado: 0xe8b734,
  sem_dados: 0x5a6472,
};
const OLHOS: Record<Pose, number> = {
  ativo: 0x9fe8ff,
  trabalhando: 0xffffff,
  na_fila: 0xd9c8ff,
  concluiu: 0xc4ffd9,
  erro: 0xffb4a8,
  parado: 0x4a5462,
  pausado: 0x8d8360,
  sem_dados: 0x4a5462,
};

const ESPACO = 2.8;
const ESCALA_ROTINA = 0.6;
const ALTURA_PALCO = 0.5;
const FUNDO_ROTINAS = -3.5;
/** Larguras do desenho, em px: etiquetas por cima dele (igual ao robos.css) e ficha ao lado do robô. */
const LARGURA_COM_ETIQUETAS = 1070;
const LARGURA_FICHA_AO_LADO = 580;

/** Caixa de cantos redondos com borda chanfrada. */
function caixa(largura: number, altura: number, fundo: number, raio: number): THREE.ExtrudeGeometry {
  const x = largura / 2;
  const y = altura / 2;
  const forma = new THREE.Shape();
  forma.moveTo(-x + raio, -y);
  forma.lineTo(x - raio, -y);
  forma.quadraticCurveTo(x, -y, x, -y + raio);
  forma.lineTo(x, y - raio);
  forma.quadraticCurveTo(x, y, x - raio, y);
  forma.lineTo(-x + raio, y);
  forma.quadraticCurveTo(-x, y, -x, y - raio);
  forma.lineTo(-x, -y + raio);
  forma.quadraticCurveTo(-x, -y, -x + raio, -y);
  const borda = Math.min(0.08, fundo / 4);
  const geometria = new THREE.ExtrudeGeometry(forma, {
    depth: fundo - borda * 2,
    bevelEnabled: true,
    bevelSize: borda,
    bevelThickness: borda,
    bevelSegments: 5,
    curveSegments: 10,
  });
  geometria.translate(0, 0, -fundo / 2 + borda);
  return geometria;
}

/** Sigla da seguradora no peito do robô. */
function texturaSigla(sigla: string, cor: string): THREE.CanvasTexture | null {
  const tela = document.createElement('canvas');
  tela.width = 256;
  tela.height = 160;
  const lapis = tela.getContext('2d');
  if (!lapis) return null;
  lapis.fillStyle = '#f7f8fa';
  lapis.fillRect(0, 0, 256, 160);
  lapis.fillStyle = cor;
  lapis.font = `800 ${sigla.length > 1 ? 96 : 128}px 'Hanken Grotesk', system-ui, sans-serif`;
  lapis.textAlign = 'center';
  lapis.textBaseline = 'middle';
  lapis.fillText(sigla, 128, 86);
  const textura = new THREE.CanvasTexture(tela);
  textura.colorSpace = THREE.SRGBColorSpace;
  textura.anisotropy = 4;
  return textura;
}

function criarFormas() {
  return {
    base: new THREE.CylinderGeometry(1.05, 1.15, 0.22, 64),
    aro: new THREE.TorusGeometry(1.07, 0.035, 12, 72),
    corpo: caixa(0.95, 0.85, 0.6, 0.24),
    peito: caixa(0.56, 0.34, 0.08, 0.08),
    sigla: new THREE.PlaneGeometry(0.48, 0.3),
    cabeca: caixa(1.15, 0.8, 0.7, 0.28),
    visor: caixa(0.88, 0.46, 0.1, 0.18),
    olho: new THREE.SphereGeometry(0.075, 20, 16),
    haste: new THREE.CylinderGeometry(0.025, 0.025, 0.3, 10),
    lampada: new THREE.SphereGeometry(0.09, 20, 16),
    fone: new THREE.CylinderGeometry(0.2, 0.2, 0.14, 28),
    crista: caixa(0.16, 0.2, 0.62, 0.07),
    braco: new THREE.CylinderGeometry(0.1, 0.1, 0.55, 16),
    mao: new THREE.SphereGeometry(0.15, 20, 16),
    perna: caixa(0.28, 0.4, 0.34, 0.1),
    tampo: caixa(1.3, 0.08, 0.56, 0.03),
    note: caixa(0.62, 0.38, 0.04, 0.04),
    papel: new THREE.BoxGeometry(0.34, 0.44, 0.015),
    pilha: new THREE.BoxGeometry(0.34, 0.09, 0.42),
  };
}

type Formas = ReturnType<typeof criarFormas>;

function criarTintas() {
  return {
    branco: new THREE.MeshPhysicalMaterial({ color: '#f4f5f7', roughness: 0.38, clearcoat: 0.5, clearcoatRoughness: 0.3 }),
    grafite: new THREE.MeshPhysicalMaterial({ color: '#232a34', roughness: 0.2, clearcoat: 1, clearcoatRoughness: 0.12 }),
    pedestal: new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.7 }),
    papel: new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.9 }),
  };
}

function criarRobo(
  robo: string,
  ordem: number,
  total: number,
  ehRotina: boolean,
  formas: Formas,
  tintas: ReturnType<typeof criarTintas>,
) {
  const visual = Object.hasOwn(VISUAL, robo) ? VISUAL[robo] : undefined;
  const { cor, sigla, enfeite } = visual ?? PADRAO;
  const grupo = new THREE.Group();
  grupo.name = robo;

  const peca = (
    pai: THREE.Object3D,
    forma: THREE.BufferGeometry,
    tinta: THREE.Material,
    x = 0,
    y = 0,
    z = 0,
  ) => {
    const malha = new THREE.Mesh(forma, tinta);
    malha.position.set(x, y, z);
    malha.castShadow = true;
    malha.receiveShadow = true;
    pai.add(malha);
    return malha;
  };

  const pintura = new THREE.MeshPhysicalMaterial({ color: cor, roughness: 0.36, clearcoat: 0.7, clearcoatRoughness: 0.22 });
  const brilho = new THREE.MeshStandardMaterial({ color: cor, emissive: cor, emissiveIntensity: 0.4 });
  const luz = new THREE.MeshStandardMaterial({ color: '#ffffff', emissive: LUZ.sem_dados });
  const brilhoOlhos = new THREE.MeshBasicMaterial({ color: OLHOS.sem_dados });

  peca(grupo, formas.base, tintas.pedestal, 0, 0.11);
  const aro = peca(grupo, formas.aro, brilho, 0, 0.23);
  aro.rotation.x = Math.PI / 2;
  aro.castShadow = false;
  for (const lado of [-1, 1]) peca(grupo, formas.perna, tintas.grafite, lado * 0.25, 0.42, 0.04);

  const corpo = new THREE.Group();
  grupo.add(corpo);
  peca(corpo, formas.corpo, pintura);
  peca(corpo, formas.peito, tintas.branco, 0, 0.03, 0.34);
  const textura = texturaSigla(sigla, ehRotina ? '#4a5462' : cor);
  if (textura) {
    const adesivo = new THREE.MeshStandardMaterial({ map: textura, roughness: 0.5 });
    peca(corpo, formas.sigla, adesivo, 0, 0.03, 0.386).castShadow = false;
  }

  const cabeca = new THREE.Group();
  grupo.add(cabeca);
  peca(cabeca, formas.cabeca, tintas.branco);
  peca(cabeca, formas.visor, tintas.grafite, 0, 0, 0.42);
  const olhos = [-1, 1].map((lado) => peca(cabeca, formas.olho, brilhoOlhos, lado * 0.2, 0, 0.48));
  if (enfeite === 'duas_antenas') {
    for (const lado of [-1, 1]) {
      peca(cabeca, formas.haste, tintas.grafite, lado * 0.3, 0.55);
      peca(cabeca, formas.lampada, luz, lado * 0.3, 0.73);
    }
  } else if (enfeite === 'crista') {
    peca(cabeca, formas.crista, pintura, 0, 0.5);
    peca(cabeca, formas.lampada, luz, 0, 0.66);
  } else {
    peca(cabeca, formas.haste, tintas.grafite, 0, 0.58);
    peca(cabeca, formas.lampada, luz, 0, 0.77);
  }
  if (enfeite === 'fones') {
    for (const lado of [-1, 1]) peca(cabeca, formas.fone, pintura, lado * 0.66).rotation.z = Math.PI / 2;
  }

  const bracos = [-1, 1].map((lado) => {
    const braco = new THREE.Group();
    braco.position.set(lado * 0.6, 1.3, 0);
    peca(braco, formas.braco, tintas.branco, 0, -0.25);
    peca(braco, formas.mao, pintura, 0, -0.56);
    grupo.add(braco);
    return braco;
  });

  const mesa = new THREE.Group();
  mesa.name = 'mesa';
  mesa.visible = false;
  peca(mesa, formas.tampo, tintas.branco, 0, 0.92, 0.98);
  peca(mesa, formas.note, tintas.grafite, 0, 1.14, 1.06).rotation.x = 0.25;
  peca(mesa, formas.pilha, tintas.papel, 0.46, 1, 0.94);
  grupo.add(mesa);

  const papeis = [0, 1, 2].map(() => {
    const papel = peca(grupo, formas.papel, tintas.papel);
    papel.visible = false;
    return papel;
  });

  if (ehRotina) {
    grupo.scale.setScalar(ESCALA_ROTINA);
    grupo.position.set(0, ALTURA_PALCO, FUNDO_ROTINAS);
  } else {
    grupo.position.set((ordem - (total - 1) / 2) * ESPACO, 0, 0);
  }

  return {
    robo, grupo, corpo, cabeca, olhos, bracos, mesa, papeis, brilho, luz, brilhoOlhos, ehRotina,
    fase: ordem * 1.7 + (ehRotina ? 0.8 : 0),
    pose: 'sem_dados' as Pose,
    /** 0 parado em pé, 1 com a mesa montada. */
    montada: 0,
  };
}

type RoboDesenhado = ReturnType<typeof criarRobo>;

/** Quanto o robô se mexe; parado, pausado e sem dados não têm nenhum termo de tempo. */
function animar(r: RoboDesenhado, t: number, k: number, olharX: number, olharY: number, calmo: boolean) {
  const { pose, fase } = r;
  const trabalha = pose === 'trabalhando';
  const imovel = pose === 'parado' || pose === 'pausado' || pose === 'sem_dados';

  r.luz.emissive.setHex(LUZ[pose]);
  const naFila = pose === 'na_fila';
  const concluiu = pose === 'concluiu';
  r.luz.emissiveIntensity = pose === 'erro' ? 0.6 + 0.6 * Math.abs(Math.sin(t * 3)) : imovel ? 0.55 : 1;
  r.brilhoOlhos.color.setHex(OLHOS[pose]);
  r.brilho.emissiveIntensity = trabalha ? 1.1 + Math.sin(t * 4) * 0.5 : imovel ? 0.05 : 0.4;

  let giro = 0;
  let queda = 0.4;
  if (trabalha) {
    giro = Math.sin(t * 1.4 + fase) * 0.12;
    queda = 0.22;
  } else if (pose === 'erro') {
    giro = Math.sin(t * 2.2) * 0.22;
    queda = 0.1;
  } else if (naFila) {
    // Olha de um lado para o outro, esperando a vez.
    giro = Math.sin(t * 0.9 + fase) * 0.45;
    queda = -0.05;
  } else if (concluiu) {
    queda = -0.18;
  } else if (!imovel) {
    giro = THREE.MathUtils.clamp(olharX * 0.9 - r.grupo.position.x * 0.07, -0.6, 0.6);
    queda = olharY * 0.22;
  }
  r.cabeca.rotation.y += (giro - r.cabeca.rotation.y) * k;
  r.cabeca.rotation.x += (queda - r.cabeca.rotation.x) * k;

  const piscando = !calmo && (t + fase) % 4.2 < 0.13;
  for (const olho of r.olhos) olho.scale.y = imovel ? 0.14 : piscando ? 0.1 : 1;
  const pulo = concluiu && !calmo ? Math.abs(Math.sin(t * 6)) * 0.12 : 0;
  r.corpo.position.y = 1.02 + pulo + (imovel ? 0 : Math.sin(t * 2 + fase) * 0.015);
  r.cabeca.position.y = pulo + (imovel ? 1.86 : 1.92 + Math.sin(t * 2 + fase + 0.4) * 0.025);

  r.montada += ((trabalha ? 1 : 0) - r.montada) * k;
  if (r.montada < 0.002) r.montada = 0;
  r.mesa.visible = r.montada > 0;
  r.mesa.scale.setScalar(Math.max(0.001, r.montada));
  r.bracos.forEach((braco, lado) => {
    const digitando = -1.15 + Math.sin(t * 11 + lado * 2) * 0.12;
    const solto = imovel ? 0 : Math.sin(t * 1.6 + fase + lado * 3) * 0.05;
    // Na fila: uma mão levanta a senha. Concluiu: as duas para cima.
    const erguido = concluiu || (naFila && lado === 1);
    braco.position.y = 1.3 + pulo;
    braco.rotation.x = erguido ? 0 : r.montada * digitando + (1 - r.montada) * solto;
    braco.rotation.z = (lado ? 1 : -1) * (erguido ? 2.5 : 0.12 * (1 - r.montada));
  });
  r.papeis.forEach((papel, i) => {
    if (naFila && i === 0) {
      papel.visible = true;
      papel.position.set(0.98, 2.02 + Math.sin(t * 2.5) * 0.04, 0.1);
      papel.rotation.set(0, 0, -0.25);
      papel.scale.setScalar(1);
      return;
    }
    papel.visible = trabalha && !calmo;
    if (!papel.visible) return;
    const u = (t * 0.35 + i / 3) % 1;
    papel.position.set(-1.2 + u * 1.66, 1.05 + Math.sin(u * Math.PI) * 0.4, 1);
    papel.rotation.set(-0.4, u * 3 + i, 0.2);
    papel.scale.setScalar(Math.min(1, Math.min(u, 1 - u) * 6));
  });
}

/** Monta o desenho dentro de `alvo`. Lança erro se o navegador não abrir o WebGL. */
export function criarCena(alvo: HTMLElement, opcoes: OpcoesCena): CenaRobos {
  const render = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  try {
    return montarCena(render, alvo, opcoes);
  } catch (erro) {
    // Sem isto o contexto WebGL fica preso até o navegador recolhê-lo.
    render.domElement.remove();
    render.dispose();
    render.forceContextLoss();
    throw erro;
  }
}

function montarCena(
  render: THREE.WebGLRenderer,
  alvo: HTMLElement,
  { calmo, aoClicar, aoPosicionar, aoFalhar, seguradoras = SEGURADORAS, rotinas = ROTINAS }: OpcoesCena,
): CenaRobos {
  const tela = render.domElement;
  const { largura: larguraEtiqueta, sobreCena } = disposicaoEstudio(seguradoras.length);
  const meio = (Math.max(0, seguradoras.length - 1) / 2) * ESPACO;
  // Metade da largura visível no plano das seguradoras: a do robô da ponta mais a etiqueta dele cabem no quadro.
  const meiaVista = Math.max(meio + 1.55, meio / (0.98 - larguraEtiqueta), ESPACO * 2);
  // As rotinas ficam nos vãos da fila da frente.
  const deslocaRotinas = (seguradoras.length - rotinas.length) % 2 ? 0 : ESPACO / 2;
  render.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  render.shadowMap.enabled = true;
  render.shadowMap.type = THREE.PCFShadowMap;
  render.toneMapping = THREE.NeutralToneMapping;

  const cena = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(20, 1, 0.1, 120);

  const gerador = new THREE.PMREMGenerator(render);
  const sala = new RoomEnvironment();
  const reflexos = (() => {
    try {
      return gerador.fromScene(sala, 0.04);
    } finally {
      sala.dispose();
      gerador.dispose();
    }
  })();
  cena.environment = reflexos.texture;

  const ceu = new THREE.HemisphereLight(0xffffff, 0x9fb0c4, 1);
  const sol = new THREE.DirectionalLight(0xffffff, 2);
  sol.position.set(-5, 9, 6);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  sol.shadow.radius = 5;
  sol.shadow.normalBias = 0.03;
  const borda = Math.max(9, meio + 3);
  Object.assign(sol.shadow.camera, { left: -borda, right: borda, top: 8, bottom: -8 });
  cena.add(ceu, sol);

  const sombraChao = new THREE.ShadowMaterial({ opacity: 0.16 });
  const chao = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), sombraChao);
  chao.rotation.x = -Math.PI / 2;
  chao.receiveShadow = true;
  const tintaPalco = new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.75 });
  const palco = new THREE.Mesh(caixa(ESPACO * Math.max(0, rotinas.length - 1) + 3.6, 2, ALTURA_PALCO, 0.9), tintaPalco);
  palco.rotation.x = -Math.PI / 2;
  palco.position.set(0, ALTURA_PALCO / 2, FUNDO_ROTINAS);
  palco.castShadow = true;
  palco.receiveShadow = true;
  palco.visible = rotinas.length > 0;
  cena.add(chao, palco);

  const formas = criarFormas();
  const tintas = criarTintas();
  const robos = [
    ...seguradoras.map((robo, i) => criarRobo(robo, i, seguradoras.length, false, formas, tintas)),
    ...rotinas.map((robo, i) => criarRobo(robo, i, rotinas.length, true, formas, tintas)),
  ];
  cena.add(...robos.map((r) => r.grupo));

  let largura = 1;
  let altura = 1;
  let foco: RoboDesenhado | null = null;
  let olharX = 0;
  let olharY = 0;
  let quadro = 0;
  let anterior = 0;
  let tempo = 0;
  let primeiro = true;
  const camPos = new THREE.Vector3();
  const camAlvo = new THREE.Vector3();
  let distancia = 1;
  const querPos = new THREE.Vector3();
  const querAlvo = new THREE.Vector3();
  const ponto = new THREE.Vector3();

  function mirar() {
    if (foco) {
      const p = foco.grupo.position;
      const escala = foco.ehRotina ? ESCALA_ROTINA : 1;
      const desvio = largura >= LARGURA_FICHA_AO_LADO ? 1.35 * escala : 0;
      querAlvo.set(p.x + desvio, p.y + 1.35 * escala, p.z);
      querPos.set(p.x + desvio, p.y + 2.6 * escala, p.z + 11.5 * escala);
      return;
    }
    querAlvo.set(olharX * 0.1, sobreCena && largura >= LARGURA_COM_ETIQUETAS ? 0.85 : 1.35, 0);
    querPos.set(olharX * 0.6, distancia * 0.24 + 0.6 - olharY * 0.35, distancia);
  }

  function desenhar(dt: number) {
    const k = calmo || primeiro ? 1 : 1 - Math.pow(0.002, dt);
    mirar();
    camPos.lerp(querPos, k);
    camAlvo.lerp(querAlvo, k);
    primeiro = false;
    camera.position.copy(camPos);
    camera.lookAt(camAlvo);
    camera.updateMatrixWorld();
    for (const r of robos) {
      // Com a câmera perto de uma rotina, a fila da frente ficaria atravessada na imagem.
      r.grupo.visible = r.ehRotina || !foco?.ehRotina || camPos.z > 6;
      animar(r, calmo ? 0 : tempo, k, calmo ? 0 : olharX, calmo ? 0 : olharY, calmo);
      const p = r.grupo.position;
      const x = ponto.copy(p).project(camera).x;
      if (r.ehRotina) ponto.set(p.x, p.y + 2.95 * ESCALA_ROTINA, p.z);
      else ponto.set(p.x, 0, p.z + 1.25);
      const { y } = ponto.project(camera);
      aoPosicionar(r.robo, Math.round((x * 0.5 + 0.5) * largura), Math.round((0.5 - y * 0.5) * altura));
    }
    render.render(cena, camera);
  }

  function passo(agora: number) {
    quadro = requestAnimationFrame(passo);
    const dt = Math.min(0.05, (agora - anterior) / 1000);
    anterior = agora;
    tempo += dt;
    desenhar(dt);
  }

  // São várias cenas na página: a que saiu da tela não gasta quadro.
  let visivel = true;
  function retomar() {
    if (calmo || quadro || document.hidden || !visivel) return;
    anterior = performance.now();
    quadro = requestAnimationFrame(passo);
  }

  function pausar() {
    cancelAnimationFrame(quadro);
    quadro = 0;
  }

  const aoMudarVisibilidade = () => (document.hidden ? pausar() : retomar());

  function medir() {
    largura = Math.max(1, alvo.clientWidth);
    altura = Math.max(1, alvo.clientHeight);
    render.setSize(largura, altura);
    camera.aspect = largura / altura;
    camera.updateProjectionMatrix();
    // A fila de seguradoras ocupa a largura e as rotinas aparecem nos vãos dela, em qualquer proporção.
    distancia = meiaVista / (Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect);
    const proporcaoFundo = (distancia - FUNDO_ROTINAS) / distancia;
    robos.filter((r) => r.ehRotina).forEach((r, i) => {
      r.grupo.position.x = ((i - (rotinas.length - 1) / 2) * ESPACO + deslocaRotinas) * proporcaoFundo;
    });
    palco.position.x = deslocaRotinas * proporcaoFundo;
    palco.scale.x = proporcaoFundo;
    desenhar(0);
  }

  function pintarTema() {
    const claro = document.documentElement.dataset.theme === 'light';
    ceu.intensity = claro ? 0.8 : 0.6;
    sol.intensity = claro ? 1.9 : 2.1;
    cena.environmentIntensity = claro ? 0.55 : 0.4;
    sombraChao.opacity = claro ? 0.2 : 0.42;
    tintaPalco.color.set(claro ? '#d3d5cf' : '#39424f');
    tintas.pedestal.color.set(claro ? '#f3f3ef' : '#56606e');
  }

  const raio = new THREE.Raycaster();
  const naTela = new THREE.Vector2();
  function sobQualRobo(evento: MouseEvent): string | null {
    const { left, top } = tela.getBoundingClientRect();
    naTela.set(((evento.clientX - left) / largura) * 2 - 1, 1 - ((evento.clientY - top) / altura) * 2);
    raio.setFromCamera(naTela, camera);
    // O Raycaster não olha `visible`: peça ou robô escondido não pode ser clicado.
    const escondido = (o: THREE.Object3D | null) => {
      for (; o; o = o.parent) if (!o.visible) return true;
      return false;
    };
    const acerto = raio.intersectObjects(robos.map((r) => r.grupo)).find((a) => !escondido(a.object));
    let peca: THREE.Object3D | null = acerto?.object ?? null;
    while (peca && !robos.some((r) => r.grupo === peca)) peca = peca.parent;
    return peca ? peca.name : null;
  }
  const aoMover = (evento: PointerEvent) => {
    tela.style.cursor = sobQualRobo(evento) ? 'pointer' : 'default';
    if (evento.pointerType !== 'mouse') return;
    olharX = naTela.x;
    olharY = -naTela.y;
  };
  const aoTocar = (evento: MouseEvent) => aoClicar(sobQualRobo(evento));
  const aoPerder = (evento: Event) => {
    evento.preventDefault();
    pausar();
    aoFalhar();
  };

  const observaTamanho = new ResizeObserver(medir);
  const observaVista =
    typeof IntersectionObserver === 'undefined'
      ? null
      : new IntersectionObserver(([entrada]) => {
          visivel = entrada?.isIntersecting ?? true;
          if (visivel) retomar();
          else pausar();
        });
  const observaTema = new MutationObserver(() => {
    pintarTema();
    desenhar(0);
  });

  pintarTema();
  alvo.append(tela);
  medir();
  observaTamanho.observe(alvo);
  observaVista?.observe(alvo);
  observaTema.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  tela.addEventListener('pointermove', aoMover);
  tela.addEventListener('click', aoTocar);
  tela.addEventListener('webglcontextlost', aoPerder);
  document.addEventListener('visibilitychange', aoMudarVisibilidade);
  retomar();

  return {
    atualizar(poses) {
      for (const r of robos) r.pose = poses[r.robo] ?? 'sem_dados';
      if (calmo) desenhar(0);
    },
    focar(robo) {
      foco = robos.find((r) => r.robo === robo) ?? null;
      if (calmo) desenhar(0);
    },
    descartar() {
      pausar();
      observaTamanho.disconnect();
      observaVista?.disconnect();
      observaTema.disconnect();
      document.removeEventListener('visibilitychange', aoMudarVisibilidade);
      tela.removeEventListener('webglcontextlost', aoPerder);
      cena.traverse((objeto) => {
        if (!(objeto instanceof THREE.Mesh)) return;
        (objeto.geometry as THREE.BufferGeometry).dispose();
        const tinta = objeto.material as THREE.Material & { map?: THREE.Texture | null };
        tinta.map?.dispose();
        tinta.dispose();
      });
      Object.values(formas).forEach((forma) => forma.dispose());
      sol.dispose();
      reflexos.dispose();
      render.dispose();
      render.forceContextLoss();
      tela.remove();
    },
  };
}
