"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { seguradorasHome } from "@/data/seguradoras-ramos";
import { primaryCta, site } from "@/data/site";

type Ponto = {
  x: number;
  y: number;
  raio: number;
  opacidade: number;
  indiceSeguradora: number;
  temLigacao: boolean;
};

type NoSeguradora = {
  id: string;
  nomeCurto: string;
  x: number;
  y: number;
  angulo: number;
};

type Pulso = {
  origemX: number;
  origemY: number;
  destinoX: number;
  destinoY: number;
  fase: number;
  velocidade: number;
  cor: string;
  paraCentro: boolean;
};

const CENTRO = 260;
const TAMANHO = 520;
const RAIO_SEGURADORAS = 118;
const RAIO_INTERNO_CORRETORAS = 166;
const RAIO_EXTERNO_CORRETORAS = 236;

function gerarNosSeguradoras(): readonly NoSeguradora[] {
  const total = seguradorasHome.length;
  return seguradorasHome.map((seg, i) => {
    const angulo = -Math.PI / 2 + (i * Math.PI * 2) / total;
    return {
      id: seg.id,
      nomeCurto: seg.nomeCurto,
      angulo,
      x: Math.round((CENTRO + Math.cos(angulo) * RAIO_SEGURADORAS) * 10) / 10,
      y: Math.round((CENTRO + Math.sin(angulo) * RAIO_SEGURADORAS) * 10) / 10,
    };
  });
}

function gerarCorretoras(qtd: number): readonly Ponto[] {
  const anguloAureo = Math.PI * (3 - Math.sqrt(5));
  const pontos: Ponto[] = [];
  for (let i = 0; i < qtd; i++) {
    const t = (i + 0.5) / qtd;
    const raio = RAIO_INTERNO_CORRETORAS + Math.sqrt(t) * (RAIO_EXTERNO_CORRETORAS - RAIO_INTERNO_CORRETORAS);
    const angulo = i * anguloAureo;
    const x = Math.round((CENTRO + Math.cos(angulo) * raio) * 10) / 10;
    const y = Math.round((CENTRO + Math.sin(angulo) * raio) * 10) / 10;
    const indiceSeguradora = i % seguradorasHome.length;
    pontos.push({
      x,
      y,
      raio: i % 9 === 0 ? 2.4 : i % 3 === 0 ? 1.7 : 1.15,
      opacidade: i % 9 === 0 ? 0.78 : i % 3 === 0 ? 0.48 : 0.28,
      indiceSeguradora,
      temLigacao: i % 7 === 0,
    });
  }
  return pontos;
}

const NOS_SEGURADORAS = gerarNosSeguradoras();
const PONTOS_CORRETORAS = gerarCorretoras(168);

const ROTULOS_ESTATICOS = new Set(["Bradesco", "Zurich", "Mapfre", "AXA", "Sompo", "EZZE"]);

function gerarPulsos(): Pulso[] {
  const pulsos: Pulso[] = [];
  const corretorasLigadas = PONTOS_CORRETORAS.filter((p) => p.temLigacao);
  corretorasLigadas.forEach((p, idx) => {
    const seg = NOS_SEGURADORAS[p.indiceSeguradora];
    pulsos.push({
      origemX: p.x,
      origemY: p.y,
      destinoX: seg.x,
      destinoY: seg.y,
      fase: (idx * 0.137) % 1,
      velocidade: 0.14 + (idx % 4) * 0.025,
      cor: "#D4A72C",
      paraCentro: false,
    });
  });

  NOS_SEGURADORAS.forEach((seg, idx) => {
    pulsos.push({
      origemX: CENTRO,
      origemY: CENTRO,
      destinoX: seg.x,
      destinoY: seg.y,
      fase: (idx * 0.193 + 0.35) % 1,
      velocidade: 0.22 + (idx % 3) * 0.03,
      cor: "#FCC400",
      paraCentro: true,
    });
  });
  return pulsos;
}

function RedeVivaCanvas({
  aoDestacar,
}: {
  aoDestacar: (nome: string | null) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const mouseRef = useRef<{ x: number; y: number } | null>(null);
  const destaqueAtualRef = useRef<string | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const pulsos = gerarPulsos();
    let visivel = true;
    let frameId = 0;
    let ultimoTempo = performance.now();

    const ajustarResolucao = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const largura = canvas.clientWidth || TAMANHO;
      const altura = canvas.clientHeight || TAMANHO;
      canvas.width = Math.round(largura * dpr);
      canvas.height = Math.round(altura * dpr);
      ctx.setTransform((largura * dpr) / TAMANHO, 0, 0, (altura * dpr) / TAMANHO, 0, 0);
    };

    ajustarResolucao();

    const observador =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver(
            (entradas) => {
              visivel = entradas[0]?.isIntersecting ?? true;
            },
            { threshold: 0.05 },
          )
        : null;
    observador?.observe(canvas);

    const aoRedimensionar = () => ajustarResolucao();
    window.addEventListener("resize", aoRedimensionar);

    const desenhar = (agora: number) => {
      const dt = Math.min((agora - ultimoTempo) / 1000, 0.05);
      ultimoTempo = agora;

      if (visivel && !document.hidden) {
        ctx.clearRect(0, 0, TAMANHO, TAMANHO);

        // 1. Halo sutil centrado na Schmid
        const halo = ctx.createRadialGradient(CENTRO, CENTRO, 12, CENTRO, CENTRO, 225);
        halo.addColorStop(0, "rgba(252, 196, 0, 0.14)");
        halo.addColorStop(0.45, "rgba(212, 167, 44, 0.05)");
        halo.addColorStop(1, "rgba(10, 14, 23, 0)");
        ctx.fillStyle = halo;
        ctx.fillRect(0, 0, TAMANHO, TAMANHO);

        // 2. Retícula orbital
        const aneis = [
          { r: 58, cor: "rgba(212, 167, 44, 0.16)", tracejado: [2, 6] },
          { r: RAIO_SEGURADORAS, cor: "rgba(212, 167, 44, 0.22)", tracejado: [] },
          { r: RAIO_INTERNO_CORRETORAS, cor: "rgba(184, 195, 214, 0.10)", tracejado: [3, 5] },
          { r: RAIO_EXTERNO_CORRETORAS, cor: "rgba(184, 195, 214, 0.08)", tracejado: [] },
        ];
        for (const anel of aneis) {
          ctx.save();
          ctx.beginPath();
          ctx.setLineDash(anel.tracejado);
          ctx.arc(CENTRO, CENTRO, anel.r, 0, Math.PI * 2);
          ctx.strokeStyle = anel.cor;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.restore();
        }

        // Identifica seguradora mais próxima do cursor (até 42px)
        let idxAtivo = -1;
        const mouse = mouseRef.current;
        if (mouse) {
          let menorDist = 44;
          NOS_SEGURADORAS.forEach((seg, idx) => {
            const dist = Math.hypot(seg.x - mouse.x, seg.y - mouse.y);
            if (dist < menorDist) {
              menorDist = dist;
              idxAtivo = idx;
            }
          });
        }

        const nomeAtivo = idxAtivo >= 0 ? NOS_SEGURADORAS[idxAtivo].nomeCurto : null;
        if (nomeAtivo !== destaqueAtualRef.current) {
          destaqueAtualRef.current = nomeAtivo;
          aoDestacar(nomeAtivo);
        }

        // 3. Conexões externas (corretoras -> anel das 14 seguradoras)
        for (const p of PONTOS_CORRETORAS) {
          if (!p.temLigacao) continue;
          const seg = NOS_SEGURADORAS[p.indiceSeguradora];
          const ativa = p.indiceSeguradora === idxAtivo;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(seg.x, seg.y);
          ctx.strokeStyle = ativa ? "rgba(252, 196, 0, 0.42)" : "rgba(140, 154, 178, 0.14)";
          ctx.lineWidth = ativa ? 1.15 : 0.7;
          ctx.stroke();
        }

        // 4. Conexões radiais (Schmid -> 14 seguradoras)
        NOS_SEGURADORAS.forEach((seg, idx) => {
          const ativa = idx === idxAtivo;
          ctx.beginPath();
          ctx.moveTo(CENTRO, CENTRO);
          ctx.lineTo(seg.x, seg.y);
          ctx.strokeStyle = ativa ? "rgba(252, 196, 0, 0.9)" : "rgba(212, 167, 44, 0.28)";
          ctx.lineWidth = ativa ? 1.8 : 0.95;
          ctx.stroke();
        });

        // 5. Pulsos luminosos em movimento contínuo
        for (const pulso of pulsos) {
          pulso.fase = (pulso.fase + pulso.velocidade * dt) % 1;
          const px = pulso.origemX + (pulso.destinoX - pulso.origemX) * pulso.fase;
          const py = pulso.origemY + (pulso.destinoY - pulso.origemY) * pulso.fase;
          const alfa = Math.sin(pulso.fase * Math.PI);
          ctx.beginPath();
          ctx.arc(px, py, pulso.paraCentro ? 2.4 : 1.8, 0, Math.PI * 2);
          ctx.fillStyle = pulso.paraCentro
            ? `rgba(252, 196, 0, ${0.85 * alfa})`
            : `rgba(212, 167, 44, ${0.65 * alfa})`;
          ctx.fill();
        }

        // 6. Constelação externa (650+ corretoras)
        for (const p of PONTOS_CORRETORAS) {
          const ativa = p.indiceSeguradora === idxAtivo;
          ctx.beginPath();
          ctx.arc(p.x, p.y, ativa ? p.raio + 0.6 : p.raio, 0, Math.PI * 2);
          ctx.fillStyle = ativa
            ? "rgba(252, 196, 0, 0.85)"
            : `rgba(184, 195, 214, ${p.opacidade})`;
          ctx.fill();
        }

        // 7. Os 14 nós de seguradoras
        NOS_SEGURADORAS.forEach((seg, idx) => {
          const ativa = idx === idxAtivo;
          ctx.beginPath();
          ctx.arc(seg.x, seg.y, ativa ? 7.5 : 4.2, 0, Math.PI * 2);
          ctx.fillStyle = ativa ? "rgba(252, 196, 0, 0.22)" : "rgba(212, 167, 44, 0.14)";
          ctx.fill();

          ctx.beginPath();
          ctx.arc(seg.x, seg.y, ativa ? 4 : 2.6, 0, Math.PI * 2);
          ctx.fillStyle = ativa ? "#FCC400" : "#D4A72C";
          ctx.fill();

          if (ativa || ROTULOS_ESTATICOS.has(seg.nomeCurto)) {
            const desloc = 14;
            const tx = seg.x + Math.cos(seg.angulo) * desloc;
            const ty = seg.y + Math.sin(seg.angulo) * desloc;
            ctx.font = ativa ? "600 11px var(--font-public-sans), sans-serif" : "500 10px var(--font-public-sans), sans-serif";
            ctx.textAlign = Math.cos(seg.angulo) >= 0 ? "left" : "right";
            ctx.textBaseline = "middle";
            ctx.fillStyle = ativa ? "#FCC400" : "rgba(243, 245, 249, 0.72)";
            ctx.fillText(seg.nomeCurto, tx, ty);
          }
        });
      }

      frameId = window.requestAnimationFrame(desenhar);
    };

    frameId = window.requestAnimationFrame(desenhar);

    return () => {
      window.cancelAnimationFrame(frameId);
      window.removeEventListener("resize", aoRedimensionar);
      observador?.disconnect();
    };
  }, [aoDestacar]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      onPointerMove={(e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        mouseRef.current = {
          x: ((e.clientX - rect.left) / rect.width) * TAMANHO,
          y: ((e.clientY - rect.top) / rect.height) * TAMANHO,
        };
      }}
      onPointerLeave={() => {
        mouseRef.current = null;
        destaqueAtualRef.current = null;
        aoDestacar(null);
      }}
      className="h-full w-full"
    />
  );
}

function RedeVivaEstatica() {
  return (
    <svg
      viewBox={`0 0 ${TAMANHO} ${TAMANHO}`}
      aria-hidden="true"
      className="h-full w-full"
    >
      <defs>
        <radialGradient id="schmid-rede-halo" cx="50%" cy="50%" r="48%">
          <stop offset="0%" stopColor="#FCC400" stopOpacity="0.16" />
          <stop offset="50%" stopColor="#D4A72C" stopOpacity="0.05" />
          <stop offset="100%" stopColor="#0A0E17" stopOpacity="0" />
        </radialGradient>
      </defs>

      <rect width={TAMANHO} height={TAMANHO} fill="url(#schmid-rede-halo)" />

      {/* Anéis orbitais */}
      <circle cx={CENTRO} cy={CENTRO} r={58} fill="none" stroke="rgba(212,167,44,0.18)" strokeDasharray="2 6" />
      <circle cx={CENTRO} cy={CENTRO} r={RAIO_SEGURADORAS} fill="none" stroke="rgba(212,167,44,0.24)" />
      <circle cx={CENTRO} cy={CENTRO} r={RAIO_INTERNO_CORRETORAS} fill="none" stroke="rgba(184,195,214,0.12)" strokeDasharray="3 5" />
      <circle cx={CENTRO} cy={CENTRO} r={RAIO_EXTERNO_CORRETORAS} fill="none" stroke="rgba(184,195,214,0.08)" />

      {/* Conexões das corretoras para as seguradoras */}
      {PONTOS_CORRETORAS.filter((p) => p.temLigacao).map((p, idx) => {
        const seg = NOS_SEGURADORAS[p.indiceSeguradora];
        return (
          <line
            key={`lig-${idx}`}
            x1={p.x}
            y1={p.y}
            x2={seg.x}
            y2={seg.y}
            stroke="rgba(140,154,178,0.16)"
            strokeWidth="0.75"
          />
        );
      })}

      {/* Conexões radiais Schmid -> 14 seguradoras */}
      {NOS_SEGURADORAS.map((seg) => (
        <line
          key={`rad-${seg.id}`}
          x1={CENTRO}
          y1={CENTRO}
          x2={seg.x}
          y2={seg.y}
          stroke="rgba(212,167,44,0.32)"
          strokeWidth="1"
        />
      ))}

      {/* Constelação externa (650+ corretoras) */}
      {PONTOS_CORRETORAS.map((p, idx) => (
        <circle
          key={`cor-${idx}`}
          cx={p.x}
          cy={p.y}
          r={p.raio}
          fill="#B8C3D6"
          fillOpacity={p.opacidade}
        />
      ))}

      {/* 14 seguradoras parceiras */}
      {NOS_SEGURADORAS.map((seg) => {
        const exibirRotulo = ROTULOS_ESTATICOS.has(seg.nomeCurto);
        const alinhamento = Math.cos(seg.angulo) >= 0 ? "start" : "end";
        const tx = Math.round((seg.x + Math.cos(seg.angulo) * 14) * 10) / 10;
        const ty = Math.round((seg.y + Math.sin(seg.angulo) * 14) * 10) / 10;
        return (
          <g key={seg.id}>
            <circle cx={seg.x} cy={seg.y} r={5} fill="#D4A72C" fillOpacity="0.18" />
            <circle cx={seg.x} cy={seg.y} r={2.8} fill="#FCC400" />
            {exibirRotulo ? (
              <text
                x={tx}
                y={ty}
                fill="#F3F5F9"
                fillOpacity="0.78"
                fontSize="10"
                fontWeight="500"
                textAnchor={alinhamento}
                dominantBaseline="middle"
              >
                {seg.nomeCurto}
              </text>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}

export function AberturaRede() {
  const { reduzido, ponteiroFino } = usarMovimento();
  const modoAnimado = ponteiroFino && !reduzido;
  const [seguradoraFoco, setSeguradoraFoco] = useState<string | null>(null);

  return (
    <section
      aria-labelledby="hero-title"
      className="secao-escura relative overflow-hidden border-b border-linha"
    >
      {/* Profundidade arquitetônica discreta sem neon */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_60%_55%_at_76%_46%,rgba(212,167,44,0.09)_0%,transparent_72%)]"
      />

      <div className="wrap relative grid gap-10 pb-12 pt-10 sm:pt-14 lg:min-h-[calc(100svh-5rem)] lg:grid-cols-12 lg:items-center lg:gap-8 lg:py-16">
        <div className="lg:col-span-7">
          <h1 id="hero-title" className="t-display max-w-[18ch] text-tinta">
            {site.headline}
          </h1>

          <p className="t-lead mt-6 max-w-[52ch]">
            A gente cadastra sua corretora em 14 seguradoras parceiras e acompanha cotação,
            negociação e riscos especiais. Sem custo e sem produção mínima.
          </p>

          <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <Button
              asChild
              size="lg"
              className="w-full px-5 py-3.5 text-center leading-snug sm:w-auto sm:px-6"
            >
              <Link href={primaryCta.href}>
                {primaryCta.label}
                <ArrowRight aria-hidden="true" className="size-5" />
              </Link>
            </Button>
            <Button
              asChild
              variant="outline-light"
              size="lg"
              className="w-full whitespace-nowrap px-5 sm:w-auto"
            >
              <Link href="/contato?perfil=cliente">Preciso de um seguro</Link>
            </Button>
          </div>

          <dl className="mt-10 grid max-w-xl grid-cols-2 gap-6 border-t border-linha pt-6 sm:grid-cols-3">
            <div>
              <dt className="text-sm text-tinta-suave">Corretoras parceiras</dt>
              <dd className="font-display mt-1 text-2xl font-bold tabular-nums text-tinta sm:text-3xl">
                Mais de 650
              </dd>
            </div>
            <div>
              <dt className="text-sm text-tinta-suave">Seguradoras</dt>
              <dd className="font-display mt-1 text-2xl font-bold tabular-nums text-tinta sm:text-3xl">
                {seguradorasHome.length}
              </dd>
            </div>
            <div className="col-span-2 sm:col-span-1">
              <dt className="text-sm text-tinta-suave">Retorno do cadastro</dt>
              <dd className="font-display mt-1 text-2xl font-bold tabular-nums text-tinta sm:text-3xl">
                1 dia útil
              </dd>
            </div>
          </dl>

          <p className="mt-6 text-[0.9375rem] text-tinta-2">
            Já é parceira?{" "}
            <Link href="/contato?perfil=parceira" className="link">
              Fale com a equipe
            </Link>
          </p>
        </div>

        {/* Visualização da rede: 650+ corretoras -> Schmid -> 14 seguradoras */}
        <div className="lg:col-span-5">
          <div
            data-rede-viva={modoAnimado ? "animada" : "estatica"}
            className="relative mx-auto aspect-square w-full max-w-[440px] rounded-xs border border-linha/80 bg-superficie/50 p-3 sm:p-4 lg:max-w-none"
          >
            <span className="sr-only">
              Diagrama da rede Schmid conectando 650+ corretoras parceiras às 14
              seguradoras com a Schmid no centro.
            </span>

            <div className="relative h-full w-full">
              {modoAnimado ? (
                <RedeVivaCanvas aoDestacar={setSeguradoraFoco} />
              ) : (
                <RedeVivaEstatica />
              )}

              {/* Núcleo central Schmid em HTML real para nitidez absoluta */}
              <div
                aria-hidden="true"
                className="pointer-events-none absolute left-1/2 top-1/2 flex size-16 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-acao/80 bg-fundo shadow-[0_0_28px_rgba(252,196,0,0.22)] sm:size-[72px]"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/monograma-96.webp"
                  alt=""
                  width={38}
                  height={38}
                  decoding="async"
                  className="size-9 object-contain sm:size-10"
                />
              </div>
            </div>

            {/* Legenda técnica integrada ao quadro */}
            <div className="pointer-events-none absolute inset-x-3 bottom-3 flex flex-wrap items-center justify-between gap-2 border-t border-linha/70 bg-fundo/80 px-3 py-2 text-xs text-tinta-2 sm:inset-x-4 sm:bottom-4">
              <span className="flex items-center gap-3">
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="size-2 rounded-full bg-tinta-2/70" />
                  650+ corretoras
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="size-2 rounded-full bg-acao" />
                  14 seguradoras
                </span>
              </span>
              {seguradoraFoco ? (
                <span className="font-semibold text-acao">{seguradoraFoco}</span>
              ) : (
                <span className="text-tinta-suave">Schmid no centro</span>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
