"use client";

import { useCallback, useEffect, useRef } from "react";
import { LazyMotion, domAnimation, m } from "motion/react";
import { EVENTO_TEMA, lerTemaNoDocumento, type Tema } from "@/lib/tema";
import {
  CENTRO_CONSTELACAO,
  NOS_SEGURADORAS,
  PONTOS_CORRETORAS,
  RAIO_EXTERNO_CORRETORAS,
  RAIO_INTERNO_CORRETORAS,
  RAIO_NUCLEO,
  RAIO_SEGURADORAS,
  TAMANHO_CONSTELACAO,
  type NoSeguradora,
} from "./constelacao-dados";

export interface ConstelacaoAnimadaProps {
  seguradoraDestaque: NoSeguradora | null;
  aoDestacar: (no: NoSeguradora | null) => void;
  aoSelecionar: (id: string, gatilho: HTMLElement) => void;
  painelAberto: boolean;
}

interface FeixeLuz {
  indiceCorretora: number;
  indiceSeguradora: number;
  progresso: number;
  velocidade: number;
  curvaturaEntrada: number;
  curvaturaSaida: number;
  passouCentro: boolean;
}

interface OndaCentro {
  progresso: number;
}

interface ImpactoSeguradora {
  indiceSeguradora: number;
  progresso: number;
}

const VELOCIDADE_ORBITA_RAD_S = 0.068; // ~92s por volta completa: calmo e elegante
const VELOCIDADE_CORRETORAS_RAD_S = -0.012;
const DURACAO_ENTRADA_CORRETORAS_S = 0.56;
const ATRASO_ENTRADA_CORRETORAS_S = 0.54; // 0.54s + 0.56s = 1.10s (< 1,2s total)
const EASE_ENTRADA: [number, number, number, number] = [0.23, 1, 0.32, 1];

// Corretoras selecionadas com boa distribuição para disparar feixes calmos.
const ORIGENS_FEIXES = PONTOS_CORRETORAS.map((p, idx) => ({ p, idx }))
  .filter(({ p }) => p.temLigacao)
  .map(({ idx }) => idx);

function pontoQuadBezier(
  t: number,
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number,
): [number, number] {
  const u = 1 - t;
  return [
    u * u * x0 + 2 * u * t * cx + t * t * x1,
    u * u * y0 + 2 * u * t * cy + t * t * y1,
  ];
}

function pontoControleCurva(
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  deslocamento: number,
): [number, number] {
  const mx = (x0 + x1) * 0.5;
  const my = (y0 + y1) * 0.5;
  const dx = x1 - x0;
  const dy = y1 - y0;
  const len = Math.hypot(dx, dy) || 1;
  return [mx - (dy / len) * deslocamento, my + (dx / len) * deslocamento];
}

function criarFeixe(semente: number, progressoInicial: number): FeixeLuz {
  const origemIdx = ORIGENS_FEIXES[semente % ORIGENS_FEIXES.length] ?? 0;
  const ponto = PONTOS_CORRETORAS[origemIdx];
  return {
    indiceCorretora: origemIdx,
    indiceSeguradora: (ponto.indiceSeguradora + semente) % NOS_SEGURADORAS.length,
    progresso: progressoInicial,
    velocidade: 0.34 + (semente % 3) * 0.035, // ~2,7s por travessia completa
    curvaturaEntrada: semente % 2 === 0 ? 22 : -22,
    curvaturaSaida: semente % 2 === 0 ? -16 : 16,
    passouCentro: progressoInicial >= 0.52,
  };
}

function easeOutCubic(t: number): number {
  const c = Math.max(0, Math.min(1, t));
  return 1 - Math.pow(1 - c, 3);
}

export function ConstelacaoAnimada({
  seguradoraDestaque,
  aoDestacar,
  aoSelecionar,
  painelAberto,
}: ConstelacaoAnimadaProps) {
  const palcoRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const camadaCanvasRef = useRef<HTMLDivElement>(null);
  const anelRef = useRef<HTMLDivElement>(null);
  const nucleoRef = useRef<HTMLDivElement>(null);
  const contraRotRefs = useRef<(HTMLDivElement | null)[]>([]);
  const chipRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const timersPulsoRef = useRef<Map<number, number>>(new Map());

  const estadoRef = useRef({
    idxAtivo: -1,
    pausado: false,
    tema: "escuro" as Tema,
    alvoParallaxX: 0,
    alvoParallaxY: 0,
    parallaxX: 0,
    parallaxY: 0,
    rectPalco: { left: 0, top: 0, width: TAMANHO_CONSTELACAO, height: TAMANHO_CONSTELACAO },
  });

  useEffect(() => {
    estadoRef.current.idxAtivo = seguradoraDestaque ? seguradoraDestaque.indice : -1;
    estadoRef.current.pausado = seguradoraDestaque !== null || painelAberto;
  }, [seguradoraDestaque, painelAberto]);

  const dispararAcendimentoChip = useCallback((indiceSeguradora: number) => {
    const botao = chipRefs.current[indiceSeguradora];
    if (!botao) return;
    botao.dataset.atingida = "true";
    const anterior = timersPulsoRef.current.get(indiceSeguradora);
    if (anterior !== undefined) window.clearTimeout(anterior);
    const id = window.setTimeout(() => {
      if (chipRefs.current[indiceSeguradora]) {
        delete chipRefs.current[indiceSeguradora]!.dataset.atingida;
      }
      timersPulsoRef.current.delete(indiceSeguradora);
    }, 680);
    timersPulsoRef.current.set(indiceSeguradora, id);
  }, []);

  useEffect(() => {
    const timersAtuais = timersPulsoRef.current;
    return () => {
      for (const timer of timersAtuais.values()) {
        window.clearTimeout(timer);
      }
      timersAtuais.clear();
    };
  }, []);

  useEffect(() => {
    const atualizarTema = () => {
      estadoRef.current.tema = lerTemaNoDocumento();
    };
    atualizarTema();
    window.addEventListener(EVENTO_TEMA, atualizarTema);
    const obsTema =
      typeof MutationObserver === "function"
        ? new MutationObserver(atualizarTema)
        : null;
    obsTema?.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-tema"],
    });
    return () => {
      window.removeEventListener(EVENTO_TEMA, atualizarTema);
      obsTema?.disconnect();
    };
  }, []);

  useEffect(() => {
    const palco = palcoRef.current;
    const canvas = canvasRef.current;
    if (!palco || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let visivel = true;
    let oculto = typeof document !== "undefined" ? document.hidden : false;
    let frameId = 0;
    let rodando = false;
    let ultimoTempo = performance.now();
    let tempoDecorrido = 0;
    let anguloOrbita = 0;
    let anguloCorretoras = 0;
    let velocidadeOrbitaAtual = VELOCIDADE_ORBITA_RAD_S;
    let contadorSemente = 4;

    // 4 feixes calmos com fases espaçadas
    const feixes: FeixeLuz[] = [
      criarFeixe(0, 0.02),
      criarFeixe(1, 0.28),
      criarFeixe(2, 0.56),
      criarFeixe(3, 0.81),
    ];
    const ondasCentro: OndaCentro[] = [];
    const impactos: ImpactoSeguradora[] = [];

    const atualizarMedidas = () => {
      const rect = palco.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        estadoRef.current.rectPalco = {
          left: rect.left,
          top: rect.top,
          width: rect.width,
          height: rect.height,
        };
      }
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const largura = canvas.clientWidth || TAMANHO_CONSTELACAO;
      const altura = canvas.clientHeight || TAMANHO_CONSTELACAO;
      const wPx = Math.round(largura * dpr);
      const hPx = Math.round(altura * dpr);
      if (canvas.width !== wPx || canvas.height !== hPx) {
        canvas.width = wPx;
        canvas.height = hPx;
      }
      ctx.setTransform(
        wPx / TAMANHO_CONSTELACAO,
        0,
        0,
        hPx / TAMANHO_CONSTELACAO,
        0,
        0,
      );
    };

    atualizarMedidas();

    const resizeObserver =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(() => atualizarMedidas())
        : null;
    resizeObserver?.observe(palco);

    const desenhar = (agora: number) => {
      if (!visivel || oculto) {
        rodando = false;
        return;
      }

      const dt = Math.min((agora - ultimoTempo) / 1000, 0.05);
      ultimoTempo = agora;
      tempoDecorrido += dt;

      const estado = estadoRef.current;
      const temaClaro = estado.tema === "claro";
      const idxAtivo = estado.idxAtivo;

      // Desaceleração física suave ao pausar no hover/foco
      const velAlvo = estado.pausado ? 0 : VELOCIDADE_ORBITA_RAD_S;
      velocidadeOrbitaAtual += (velAlvo - velocidadeOrbitaAtual) * Math.min(1, dt * 8.5);
      anguloOrbita += velocidadeOrbitaAtual * dt;
      if (!estado.pausado) {
        anguloCorretoras += VELOCIDADE_CORRETORAS_RAD_S * dt;
      }

      // Parallax suave do mouse (lerp com amortecimento orgânico)
      const fatorParallax = Math.min(1, dt * 7.5);
      estado.parallaxX += (estado.alvoParallaxX - estado.parallaxX) * fatorParallax;
      estado.parallaxY += (estado.alvoParallaxY - estado.parallaxY) * fatorParallax;

      const px = estado.parallaxX;
      const py = estado.parallaxY;

      // Sincroniza transformações GPU no DOM (anel + contra-rotação dos 14 chips + núcleo)
      const deg = (anguloOrbita * 180) / Math.PI;
      if (camadaCanvasRef.current) {
        camadaCanvasRef.current.style.transform = `translate3d(${(px * 4.5).toFixed(2)}px, ${(py * 4.5).toFixed(2)}px, 0)`;
      }
      if (anelRef.current) {
        anelRef.current.style.transform = `translate3d(${(px * 9).toFixed(2)}px, ${(py * 9).toFixed(2)}px, 0) rotate(${deg.toFixed(3)}deg)`;
      }
      if (nucleoRef.current) {
        nucleoRef.current.style.transform = `translate3d(calc(-50% + ${(px * 13).toFixed(2)}px), calc(-50% + ${(py * 13).toFixed(2)}px), 0)`;
      }
      const rotNeg = `translate(-50%, -50%) rotate(${(-deg).toFixed(3)}deg)`;
      for (let i = 0; i < NOS_SEGURADORAS.length; i++) {
        const el = contraRotRefs.current[i];
        if (el) el.style.transform = rotNeg;
      }

      // Progresso da fase 3 da entrada (corretoras surgindo entre 0.54s e 1.10s)
      const progressoCorretoras = easeOutCubic(
        (tempoDecorrido - ATRASO_ENTRADA_CORRETORAS_S) / DURACAO_ENTRADA_CORRETORAS_S,
      );
      const progressoAneis = easeOutCubic(tempoDecorrido / 0.72);
      const progressoFeixes = easeOutCubic((tempoDecorrido - 0.85) / 0.35);

      ctx.clearRect(0, 0, TAMANHO_CONSTELACAO, TAMANHO_CONSTELACAO);

      // 1. Halo radial central pulsando devagar
      const pulsoHalo = 0.5 + 0.5 * Math.sin(tempoDecorrido * 1.25);
      const halo = ctx.createRadialGradient(
        CENTRO_CONSTELACAO,
        CENTRO_CONSTELACAO,
        14,
        CENTRO_CONSTELACAO,
        CENTRO_CONSTELACAO,
        245,
      );
      const alfaCentro = (temaClaro ? 0.19 : 0.16) + pulsoHalo * 0.05;
      halo.addColorStop(0, `rgba(252, 196, 0, ${alfaCentro.toFixed(3)})`);
      halo.addColorStop(0.36, `rgba(212, 167, 44, ${(0.065 + pulsoHalo * 0.02).toFixed(3)})`);
      halo.addColorStop(0.75, "rgba(18, 28, 48, 0.03)");
      halo.addColorStop(1, "rgba(10, 14, 23, 0)");
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, TAMANHO_CONSTELACAO, TAMANHO_CONSTELACAO);

      // 2. Retícula orbital com precisão arquitetônica
      if (progressoAneis > 0.01) {
        const aneis: Array<{ r: number; cor: string; tracejado: number[]; espessura: number }> = [
          {
            r: RAIO_NUCLEO + 24,
            cor: `rgba(212, 167, 44, ${(0.18 * progressoAneis).toFixed(3)})`,
            tracejado: [2, 6],
            espessura: 0.9,
          },
          {
            r: RAIO_SEGURADORAS,
            cor: temaClaro
              ? `rgba(252, 196, 0, ${(0.28 * progressoAneis).toFixed(3)})`
              : `rgba(212, 167, 44, ${(0.24 * progressoAneis).toFixed(3)})`,
            tracejado: [],
            espessura: 1.05,
          },
          {
            r: RAIO_INTERNO_CORRETORAS,
            cor: `rgba(184, 195, 214, ${(0.12 * progressoAneis).toFixed(3)})`,
            tracejado: [3, 6],
            espessura: 0.85,
          },
          {
            r: RAIO_EXTERNO_CORRETORAS,
            cor: `rgba(184, 195, 214, ${(0.08 * progressoAneis).toFixed(3)})`,
            tracejado: [],
            espessura: 0.8,
          },
        ];

        for (const anel of aneis) {
          ctx.save();
          ctx.beginPath();
          ctx.setLineDash(anel.tracejado);
          ctx.arc(CENTRO_CONSTELACAO, CENTRO_CONSTELACAO, anel.r, 0, Math.PI * 2);
          ctx.strokeStyle = anel.cor;
          ctx.lineWidth = anel.espessura;
          ctx.stroke();
          ctx.restore();
        }
      }

      // Pré-calcula posição atual das 14 seguradoras no mesmo ângulo da órbita DOM
      const posSeg: Array<{ x: number; y: number; angulo: number }> = [];
      for (let i = 0; i < NOS_SEGURADORAS.length; i++) {
        const a = NOS_SEGURADORAS[i].anguloBase + anguloOrbita;
        posSeg.push({
          angulo: a,
          x: CENTRO_CONSTELACAO + Math.cos(a) * RAIO_SEGURADORAS,
          y: CENTRO_CONSTELACAO + Math.sin(a) * RAIO_SEGURADORAS,
        });
      }

      // 3. Conexões radiais sutis Schmid -> 14 seguradoras
      for (let i = 0; i < posSeg.length; i++) {
        const seg = posSeg[i];
        const ativa = i === idxAtivo;
        const atenuada = idxAtivo >= 0 && !ativa;
        ctx.beginPath();
        ctx.moveTo(CENTRO_CONSTELACAO, CENTRO_CONSTELACAO);
        ctx.lineTo(seg.x, seg.y);
        if (ativa) {
          ctx.strokeStyle = "rgba(252, 196, 0, 0.92)";
          ctx.lineWidth = 1.9;
        } else {
          ctx.strokeStyle = atenuada
            ? "rgba(212, 167, 44, 0.08)"
            : `rgba(212, 167, 44, ${(0.2 * progressoAneis).toFixed(3)})`;
          ctx.lineWidth = 0.85;
        }
        ctx.stroke();
      }

      // 4. Constelação externa das 650 corretoras (fase 3 da entrada + cintilação sutil)
      const cosCor = Math.cos(anguloCorretoras);
      const sinCor = Math.sin(anguloCorretoras);

      if (progressoCorretoras > 0.01) {
        // Conexões destacadas quando o usuário foca ou passa o mouse em uma seguradora
        if (idxAtivo >= 0) {
          const segAtiva = posSeg[idxAtivo];
          for (let i = 0; i < PONTOS_CORRETORAS.length; i++) {
            const p = PONTOS_CORRETORAS[i];
            if (!p.temLigacao || p.indiceSeguradora !== idxAtivo) continue;
            const dx = p.x - CENTRO_CONSTELACAO;
            const dy = p.y - CENTRO_CONSTELACAO;
            const rx = CENTRO_CONSTELACAO + dx * cosCor - dy * sinCor;
            const ry = CENTRO_CONSTELACAO + dx * sinCor + dy * cosCor;
            const [cx, cy] = pontoControleCurva(rx, ry, CENTRO_CONSTELACAO, CENTRO_CONSTELACAO, 18);

            ctx.beginPath();
            ctx.moveTo(rx, ry);
            ctx.quadraticCurveTo(cx, cy, CENTRO_CONSTELACAO, CENTRO_CONSTELACAO);
            ctx.strokeStyle = temaClaro
              ? "rgba(252, 196, 0, 0.48)"
              : "rgba(212, 167, 44, 0.42)";
            ctx.lineWidth = 1.05;
            ctx.stroke();
          }

          // Halo focado atrás da seguradora ativa
          const brilhoAtivo = ctx.createRadialGradient(
            segAtiva.x,
            segAtiva.y,
            6,
            segAtiva.x,
            segAtiva.y,
            46,
          );
          brilhoAtivo.addColorStop(0, "rgba(252, 196, 0, 0.42)");
          brilhoAtivo.addColorStop(1, "rgba(252, 196, 0, 0)");
          ctx.fillStyle = brilhoAtivo;
          ctx.beginPath();
          ctx.arc(segAtiva.x, segAtiva.y, 46, 0, Math.PI * 2);
          ctx.fill();
        }

        // Desenha os 650 pontos com expansão radial suave durante a entrada
        const raioMaxVisivel =
          RAIO_INTERNO_CORRETORAS +
          (RAIO_EXTERNO_CORRETORAS - RAIO_INTERNO_CORRETORAS + 12) * progressoCorretoras;

        for (let i = 0; i < PONTOS_CORRETORAS.length; i++) {
          const p = PONTOS_CORRETORAS[i];
          if (p.distancia > raioMaxVisivel) continue;

          const dx = p.x - CENTRO_CONSTELACAO;
          const dy = p.y - CENTRO_CONSTELACAO;
          const rx = CENTRO_CONSTELACAO + dx * cosCor - dy * sinCor;
          const ry = CENTRO_CONSTELACAO + dx * sinCor + dy * cosCor;

          const cintilo = 0.84 + 0.16 * Math.sin(tempoDecorrido * 1.4 + p.faseCintilar);
          const alfaEntrada = Math.min(1, (raioMaxVisivel - p.distancia) / 24);
          const ativa = idxAtivo >= 0 && p.indiceSeguradora === idxAtivo;
          const atenuada = idxAtivo >= 0 && !ativa;

          ctx.beginPath();
          ctx.arc(rx, ry, ativa ? p.raio + 0.75 : p.raio, 0, Math.PI * 2);
          if (ativa) {
            ctx.fillStyle = `rgba(252, 196, 0, ${(0.92 * alfaEntrada).toFixed(3)})`;
          } else if (p.comRotulo) {
            ctx.fillStyle = `rgba(243, 211, 108, ${(0.88 * alfaEntrada).toFixed(3)})`;
          } else {
            const alfa = p.opacidade * cintilo * alfaEntrada * (atenuada ? 0.35 : 1);
            ctx.fillStyle = `rgba(184, 195, 214, ${alfa.toFixed(3)})`;
          }
          ctx.fill();

          // Micro-rótulo genérico "Corretora" (sem nomes reais) em 5 âncoras espaçadas
          if (p.comRotulo && alfaEntrada > 0.55) {
            const alfaRotulo = (atenuada ? 0.25 : 0.78) * alfaEntrada;
            const angPonto = p.angulo + anguloCorretoras;
            const deslocY = Math.sin(angPonto) >= 0 ? 10 : -10;
            ctx.font = "500 9.5px var(--font-public-sans), ui-sans-serif, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = ativa
              ? `rgba(252, 196, 0, ${alfaRotulo.toFixed(3)})`
              : `rgba(218, 226, 238, ${alfaRotulo.toFixed(3)})`;
            ctx.fillText("Corretora", rx, ry + deslocY);
          }
        }
      }

      // 5. Ondas sutis ao passar pela Schmid
      for (let i = ondasCentro.length - 1; i >= 0; i--) {
        const onda = ondasCentro[i];
        onda.progresso += dt * 1.6;
        if (onda.progresso >= 1) {
          ondasCentro.splice(i, 1);
          continue;
        }
        const e = easeOutCubic(onda.progresso);
        const r = 34 + e * 38;
        ctx.beginPath();
        ctx.arc(CENTRO_CONSTELACAO, CENTRO_CONSTELACAO, r, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(252, 196, 0, ${(0.45 * (1 - onda.progresso)).toFixed(3)})`;
        ctx.lineWidth = 1.4;
        ctx.stroke();
      }

      // 6. Anéis de impacto nas seguradoras atingidas por feixes
      for (let i = impactos.length - 1; i >= 0; i--) {
        const imp = impactos[i];
        imp.progresso += dt * 1.45;
        if (imp.progresso >= 1) {
          impactos.splice(i, 1);
          continue;
        }
        const seg = posSeg[imp.indiceSeguradora];
        const e = easeOutCubic(imp.progresso);
        const r = 18 + e * 30;
        ctx.beginPath();
        ctx.arc(seg.x, seg.y, r, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(252, 196, 0, ${(0.68 * (1 - imp.progresso)).toFixed(3)})`;
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }

      // 7. Feixes de luz (Beams): Corretora -> Schmid -> Seguradora
      if (progressoFeixes > 0.01) {
        const alfaGlobal = progressoFeixes * (idxAtivo >= 0 ? 0.35 : 1);

        for (let f = 0; f < feixes.length; f++) {
          const feixe = feixes[f];
          feixe.progresso += feixe.velocidade * dt;

          if (!feixe.passouCentro && feixe.progresso >= 0.52) {
            feixe.passouCentro = true;
            ondasCentro.push({ progresso: 0 });
          }

          if (feixe.progresso >= 1) {
            impactos.push({ indiceSeguradora: feixe.indiceSeguradora, progresso: 0 });
            if (idxAtivo < 0) {
              dispararAcendimentoChip(feixe.indiceSeguradora);
            }
            contadorSemente += 1;
            feixes[f] = criarFeixe(contadorSemente, 0);
            continue;
          }

          const pOrigem = PONTOS_CORRETORAS[feixe.indiceCorretora];
          const dx = pOrigem.x - CENTRO_CONSTELACAO;
          const dy = pOrigem.y - CENTRO_CONSTELACAO;
          const ox = CENTRO_CONSTELACAO + dx * cosCor - dy * sinCor;
          const oy = CENTRO_CONSTELACAO + dx * sinCor + dy * cosCor;
          const segDest = posSeg[feixe.indiceSeguradora];

          const naPrimeiraPerna = feixe.progresso < 0.52;
          const tLocal = naPrimeiraPerna
            ? feixe.progresso / 0.52
            : (feixe.progresso - 0.52) / 0.48;

          const x0 = naPrimeiraPerna ? ox : CENTRO_CONSTELACAO;
          const y0 = naPrimeiraPerna ? oy : CENTRO_CONSTELACAO;
          const x1 = naPrimeiraPerna ? CENTRO_CONSTELACAO : segDest.x;
          const y1 = naPrimeiraPerna ? CENTRO_CONSTELACAO : segDest.y;
          const curv = naPrimeiraPerna ? feixe.curvaturaEntrada : feixe.curvaturaSaida;
          const [cx, cy] = pontoControleCurva(x0, y0, x1, y1, curv);

          // Trilha fantasma muito sutil do percurso atual
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.quadraticCurveTo(cx, cy, x1, y1);
          ctx.strokeStyle = temaClaro
            ? `rgba(252, 196, 0, ${(0.18 * alfaGlobal).toFixed(3)})`
            : `rgba(212, 167, 44, ${(0.13 * alfaGlobal).toFixed(3)})`;
          ctx.lineWidth = 0.85;
          ctx.stroke();

          // Cauda luminosa com gradiente linear suave
          const tInicio = Math.max(0, tLocal - 0.24);
          const [hx, hy] = pontoQuadBezier(tLocal, x0, y0, cx, cy, x1, y1);
          const [tx, ty] = pontoQuadBezier(tInicio, x0, y0, cx, cy, x1, y1);

          const grad = ctx.createLinearGradient(tx, ty, hx, hy);
          grad.addColorStop(0, "rgba(212, 167, 44, 0)");
          grad.addColorStop(
            0.55,
            temaClaro
              ? `rgba(212, 167, 44, ${(0.62 * alfaGlobal).toFixed(3)})`
              : `rgba(212, 167, 44, ${(0.55 * alfaGlobal).toFixed(3)})`,
          );
          grad.addColorStop(1, `rgba(255, 240, 179, ${(0.98 * alfaGlobal).toFixed(3)})`);

          ctx.beginPath();
          const passos = 10;
          for (let s = 0; s <= passos; s++) {
            const st = tInicio + ((tLocal - tInicio) * s) / passos;
            const [sx, sy] = pontoQuadBezier(st, x0, y0, cx, cy, x1, y1);
            if (s === 0) ctx.moveTo(sx, sy);
            else ctx.lineTo(sx, sy);
          }
          ctx.strokeStyle = grad;
          ctx.lineWidth = naPrimeiraPerna ? 1.85 : 2.3;
          ctx.lineCap = "round";
          ctx.stroke();

          // Ponta brilhante do feixe
          const brilhoPonta = ctx.createRadialGradient(hx, hy, 0.5, hx, hy, 8);
          brilhoPonta.addColorStop(0, `rgba(255, 248, 220, ${(0.95 * alfaGlobal).toFixed(3)})`);
          brilhoPonta.addColorStop(0.45, `rgba(252, 196, 0, ${(0.65 * alfaGlobal).toFixed(3)})`);
          brilhoPonta.addColorStop(1, "rgba(252, 196, 0, 0)");
          ctx.fillStyle = brilhoPonta;
          ctx.beginPath();
          ctx.arc(hx, hy, 8, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      frameId = window.requestAnimationFrame(desenhar);
    };

    const iniciarLoop = () => {
      if (rodando || !visivel || oculto) return;
      rodando = true;
      ultimoTempo = performance.now();
      frameId = window.requestAnimationFrame(desenhar);
    };

    const pararLoop = () => {
      rodando = false;
      window.cancelAnimationFrame(frameId);
    };

    const observador =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver(
            (entradas) => {
              visivel = entradas[0]?.isIntersecting ?? true;
              if (visivel && !oculto) iniciarLoop();
              else pararLoop();
            },
            { threshold: 0.05 },
          )
        : null;
    observador?.observe(palco);

    const aoMudarVisibilidade = () => {
      oculto = document.hidden;
      if (!oculto && visivel) iniciarLoop();
      else pararLoop();
    };
    document.addEventListener("visibilitychange", aoMudarVisibilidade);

    iniciarLoop();

    return () => {
      pararLoop();
      document.removeEventListener("visibilitychange", aoMudarVisibilidade);
      observador?.disconnect();
      resizeObserver?.disconnect();
    };
  }, [dispararAcendimentoChip]);

  const atualizarParallax = (clientX: number, clientY: number) => {
    const { left, top, width, height } = estadoRef.current.rectPalco;
    if (!width || !height) return;
    const nx = ((clientX - left) / width - 0.5) * 2;
    const ny = ((clientY - top) / height - 0.5) * 2;
    estadoRef.current.alvoParallaxX = Math.max(-1, Math.min(1, nx));
    estadoRef.current.alvoParallaxY = Math.max(-1, Math.min(1, ny));
  };

  const atualizarRectNoEnter = () => {
    const palco = palcoRef.current;
    if (!palco) return;
    const rect = palco.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      estadoRef.current.rectPalco = {
        left: rect.left,
        top: rect.top,
        width: rect.width,
        height: rect.height,
      };
    }
  };

  return (
    <LazyMotion features={domAnimation}>
      <div
        ref={palcoRef}
        onPointerEnter={atualizarRectNoEnter}
        onPointerMove={(e) => atualizarParallax(e.clientX, e.clientY)}
        onPointerLeave={() => {
          estadoRef.current.alvoParallaxX = 0;
          estadoRef.current.alvoParallaxY = 0;
          aoDestacar(null);
        }}
        className="relative h-full w-full select-none"
      >
        {/* Camada 1: Canvas com 650 corretoras, retícula orbital e feixes luminosos */}
        <div ref={camadaCanvasRef} className="pointer-events-none absolute inset-0 will-change-transform">
          <canvas ref={canvasRef} aria-hidden="true" className="h-full w-full" />
        </div>

        {/* Camada 2: Anel interno das 14 seguradoras em órbita com contra-rotação */}
        <div
          ref={anelRef}
          role="group"
          aria-label="Seguradoras parceiras na constelação Schmid"
          className="absolute inset-0 will-change-transform"
        >
          {NOS_SEGURADORAS.map((no) => {
            const ativo = seguradoraDestaque?.indice === no.indice;
            return (
              <div
                key={no.seguradora.id}
                style={{ left: `${no.xPct}%`, top: `${no.yPct}%` }}
                className="absolute"
              >
                <div
                  ref={(el) => {
                    contraRotRefs.current[no.indice] = el;
                  }}
                  style={{ transform: "translate(-50%, -50%)" }}
                  className="will-change-transform"
                >
                  <m.div
                    initial={{ opacity: 0, scale: 0.88 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{
                      duration: 0.28,
                      delay: 0.16 + no.indice * 0.032,
                      ease: EASE_ENTRADA,
                    }}
                  >
                    <button
                      ref={(el) => {
                        chipRefs.current[no.indice] = el;
                      }}
                      type="button"
                      data-seguradora-chip={no.seguradora.id}
                      data-ativo={ativo ? "true" : undefined}
                      aria-label={`${no.seguradora.nome} — ${no.rotuloEspecialista}: ${no.especialistasTexto}. Abrir painel`}
                      onPointerEnter={() => aoDestacar(no)}
                      onPointerLeave={() => {
                        if (seguradoraDestaque?.indice === no.indice) aoDestacar(null);
                      }}
                      onFocus={() => aoDestacar(no)}
                      onBlur={(e) => {
                        const proximo = e.relatedTarget as HTMLElement | null;
                        if (!proximo || !anelRef.current?.contains(proximo)) {
                          aoDestacar(null);
                        }
                      }}
                      onClick={(e) => aoSelecionar(no.seguradora.id, e.currentTarget)}
                      className="constelacao-chip group relative inline-flex h-7 w-[50px] cursor-pointer items-center justify-center rounded-md px-1.5 py-1 transition-[transform,box-shadow,border-color] duration-200 ease-out active:scale-[0.95] sm:h-[31px] sm:w-[58px]"
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={no.seguradora.logo}
                        alt=""
                        aria-hidden="true"
                        width={48}
                        height={20}
                        decoding="async"
                        fetchPriority="low"
                        className="max-h-4 w-auto max-w-full object-contain transition-transform duration-200 ease-out group-hover:scale-105 sm:max-h-[20px]"
                      />
                    </button>
                  </m.div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Camada 3: Núcleo central Schmid com brilho dourado pulsando devagar */}
        <div
          ref={nucleoRef}
          aria-hidden="true"
          style={{ transform: "translate3d(-50%, -50%, 0)" }}
          className="pointer-events-none absolute left-1/2 top-1/2 will-change-transform"
        >
          <m.div
            initial={{ opacity: 0, scale: 0.9 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.34, ease: EASE_ENTRADA }}
            className="relative flex items-center justify-center"
          >
            {/* Brilho dourado externo pulsando lentamente */}
            <span className="constelacao-pulso-nucleo absolute size-28 rounded-full bg-[radial-gradient(circle,rgba(252,196,0,0.34)_0%,rgba(212,167,44,0.12)_48%,transparent_72%)] sm:size-32" />
            <span className="constelacao-pulso-anel absolute size-20 rounded-full border border-acao/35 sm:size-24" />
            {/* Medalhão central */}
            <span className="relative flex size-[72px] items-center justify-center rounded-full border border-acao/80 bg-[#0A0E17]/95 shadow-[0_0_32px_-6px_rgba(252,196,0,0.45),inset_0_1px_0_rgba(255,255,255,0.14)] sm:size-20">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src="/monograma-96.webp"
                alt=""
                width={44}
                height={44}
                decoding="async"
                fetchPriority="low"
                className="size-10 object-contain sm:size-11"
              />
            </span>
          </m.div>
        </div>
      </div>
    </LazyMotion>
  );
}
