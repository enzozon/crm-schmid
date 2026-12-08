"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { seguradorasHome, type SeguradoraResumo } from "@/data/seguradoras-ramos";
import { primaryCta, site } from "@/data/site";
import {
  CENTRO_CONSTELACAO,
  CORRETORAS_COM_ROTULO,
  NOS_SEGURADORAS,
  PONTOS_CORRETORAS_ESTATICO,
  RAIO_EXTERNO_CORRETORAS,
  RAIO_INTERNO_CORRETORAS,
  RAIO_NUCLEO,
  RAIO_SEGURADORAS,
  TAMANHO_CONSTELACAO,
  type NoSeguradora,
} from "./constelacao-dados";

// A constelação animada (Canvas + Motion) só carrega sob demanda depois do LCP e em ponteiro fino.
const ConstelacaoAnimada = dynamic(
  () => import("./constelacao-animada").then((m) => m.ConstelacaoAnimada),
  { ssr: false },
);

// O mesmo painel Radix da faixa só baixa no primeiro clique.
const PainelSeguradora = dynamic(
  () => import("./painel-seguradora").then((m) => m.PainelSeguradora),
  { ssr: false },
);

function ConstelacaoEstatica({
  seguradoraDestaque,
  aoDestacar,
  aoSelecionar,
  deferidoParaAnimacao,
}: {
  seguradoraDestaque: NoSeguradora | null;
  aoDestacar: (no: NoSeguradora | null) => void;
  aoSelecionar: (id: string, gatilho: HTMLElement) => void;
  deferidoParaAnimacao: boolean;
}) {
  const grupoRef = useRef<HTMLDivElement>(null);

  return (
    <div
      className={`relative h-full w-full ${deferidoParaAnimacao ? "constelacao-ssr-defer" : ""}`}
    >
      {/* Fundo vetorial estático: mesmo desenho da constelação sem órbita nem feixes */}
      <svg
        viewBox={`0 0 ${TAMANHO_CONSTELACAO} ${TAMANHO_CONSTELACAO}`}
        aria-hidden="true"
        className="pointer-events-none h-full w-full"
      >
        <defs>
          <radialGradient id="schmid-constelacao-halo" cx="50%" cy="50%" r="48%">
            <stop offset="0%" stopColor="#FCC400" stopOpacity="0.18" />
            <stop offset="42%" stopColor="#D4A72C" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#0A0E17" stopOpacity="0" />
          </radialGradient>
        </defs>

        <rect
          width={TAMANHO_CONSTELACAO}
          height={TAMANHO_CONSTELACAO}
          fill="url(#schmid-constelacao-halo)"
        />

        {/* Anéis orbitais */}
        <circle
          cx={CENTRO_CONSTELACAO}
          cy={CENTRO_CONSTELACAO}
          r={RAIO_NUCLEO + 24}
          fill="none"
          stroke="rgba(212,167,44,0.18)"
          strokeDasharray="2 6"
        />
        <circle
          cx={CENTRO_CONSTELACAO}
          cy={CENTRO_CONSTELACAO}
          r={RAIO_SEGURADORAS}
          fill="none"
          stroke="rgba(212,167,44,0.25)"
        />
        <circle
          cx={CENTRO_CONSTELACAO}
          cy={CENTRO_CONSTELACAO}
          r={RAIO_INTERNO_CORRETORAS}
          fill="none"
          stroke="rgba(184,195,214,0.12)"
          strokeDasharray="3 6"
        />
        <circle
          cx={CENTRO_CONSTELACAO}
          cy={CENTRO_CONSTELACAO}
          r={RAIO_EXTERNO_CORRETORAS}
          fill="none"
          stroke="rgba(184,195,214,0.08)"
        />

        {/* Conexões radiais Schmid -> 14 seguradoras */}
        {NOS_SEGURADORAS.map((no) => {
          const ativa = seguradoraDestaque?.indice === no.indice;
          return (
            <line
              key={`rad-${no.seguradora.id}`}
              x1={CENTRO_CONSTELACAO}
              y1={CENTRO_CONSTELACAO}
              x2={no.x}
              y2={no.y}
              stroke={ativa ? "rgba(252,196,0,0.85)" : "rgba(212,167,44,0.22)"}
              strokeWidth={ativa ? "1.6" : "0.9"}
            />
          );
        })}

        {/* Conexões discretas de corretoras selecionadas para o centro */}
        {CORRETORAS_COM_ROTULO.map((p, idx) => (
          <line
            key={`lig-${idx}`}
            x1={p.x}
            y1={p.y}
            x2={CENTRO_CONSTELACAO}
            y2={CENTRO_CONSTELACAO}
            stroke="rgba(212,167,44,0.12)"
            strokeWidth="0.75"
          />
        ))}

        {/* Constelação externa de corretoras */}
        {PONTOS_CORRETORAS_ESTATICO.map((p, idx) => (
          <circle
            key={`cor-${idx}`}
            cx={p.x}
            cy={p.y}
            r={p.raio}
            fill={p.comRotulo ? "#F3D36C" : "#B8C3D6"}
            fillOpacity={p.opacidade}
          />
        ))}

        {/* Rótulos genéricos "Corretora" (sem nomes reais) */}
        {CORRETORAS_COM_ROTULO.map((p, idx) => {
          const deslocY = Math.sin(p.angulo) >= 0 ? 10 : -10;
          return (
            <text
              key={`rot-${idx}`}
              x={p.x}
              y={Math.round((p.y + deslocY) * 10) / 10}
              fill="#DAE2EE"
              fillOpacity="0.74"
              fontSize="9.5"
              fontWeight="500"
              textAnchor="middle"
              dominantBaseline="middle"
            >
              Corretora
            </text>
          );
        })}
      </svg>

      {/* Anel estático com as 14 logos reais em chips clicáveis */}
      <div
        ref={grupoRef}
        role="group"
        aria-label="Seguradoras parceiras na constelação Schmid"
        className="constelacao-estatica-itens absolute inset-0"
      >
        {NOS_SEGURADORAS.map((no) => {
          const ativo = seguradoraDestaque?.indice === no.indice;
          return (
            <div
              key={no.seguradora.id}
              style={{
                left: `${no.xPct}%`,
                top: `${no.yPct}%`,
                transform: "translate(-50%, -50%)",
              }}
              className="absolute"
            >
              <button
                type="button"
                data-seguradora-chip={no.seguradora.id}
                data-ativo={ativo ? "true" : undefined}
                aria-label={`${no.seguradora.nome} — ${no.rotuloEspecialista}: ${no.especialistasTexto}. Abrir painel`}
                onFocus={() => aoDestacar(no)}
                onBlur={(e) => {
                  const proximo = e.relatedTarget as HTMLElement | null;
                  if (!proximo || !grupoRef.current?.contains(proximo)) {
                    aoDestacar(null);
                  }
                }}
                onClick={(e) => aoSelecionar(no.seguradora.id, e.currentTarget)}
                className="constelacao-chip inline-flex h-6 w-[40px] cursor-pointer items-center justify-center rounded-sm px-1 py-0.5 transition-[transform,box-shadow,border-color] duration-150 ease-out active:scale-[0.95] sm:h-[31px] sm:w-[58px] sm:rounded-md sm:px-1.5 sm:py-1"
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
                  className="max-h-3.5 w-auto max-w-full object-contain sm:max-h-[20px]"
                />
              </button>
            </div>
          );
        })}
      </div>

      {/* Núcleo central Schmid estático */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-1/2 flex -translate-x-1/2 -translate-y-1/2 items-center justify-center"
      >
        <span className="absolute size-24 rounded-full bg-[radial-gradient(circle,rgba(252,196,0,0.28)_0%,rgba(212,167,44,0.08)_50%,transparent_72%)] sm:size-28" />
        <span className="relative flex size-14 items-center justify-center rounded-full border border-acao/80 bg-[#0A0E17]/95 shadow-[0_0_26px_-6px_rgba(252,196,0,0.38)] sm:size-20">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/monograma-96.webp"
            alt=""
            width={44}
            height={44}
            decoding="async"
            fetchPriority="low"
            className="size-8 object-contain sm:size-11"
          />
        </span>
      </div>
    </div>
  );
}

export function AberturaRede() {
  const { reduzido, ponteiroFino } = usarMovimento();
  const podeAnimar = ponteiroFino && !reduzido;
  const [animacaoPronta, setAnimacaoPronta] = useState(false);
  const [seguradoraDestaque, setSeguradoraDestaque] = useState<NoSeguradora | null>(null);
  const [selecionadaId, setSelecionadaId] = useState<string | null>(null);
  const [painelCarregado, setPainelCarregado] = useState(false);
  const gatilhoRef = useRef<HTMLElement | null>(null);

  if (selecionadaId !== null && !painelCarregado) {
    setPainelCarregado(true);
  }

  // Adia o dynamic import da constelação animada para logo após a primeira pintura/LCP.
  useEffect(() => {
    if (!podeAnimar) {
      return;
    }

    let cancelado = false;
    let raf1 = 0;
    let raf2 = 0;
    let timerFallback = 0;
    let lcpObserver: PerformanceObserver | null = null;

    const liberar = () => {
      if (cancelado) return;
      cancelado = true;
      lcpObserver?.disconnect();
      window.clearTimeout(timerFallback);
      setAnimacaoPronta(true);
    };

    try {
      if (typeof PerformanceObserver === "function") {
        lcpObserver = new PerformanceObserver((lista) => {
          if (lista.getEntries().length > 0) {
            raf1 = window.requestAnimationFrame(liberar);
          }
        });
        lcpObserver.observe({ type: "largest-contentful-paint", buffered: true });
      }
    } catch {
      // Navegadores sem suporte a LCP observer caem no fallback de frames abaixo.
    }

    raf2 = window.requestAnimationFrame(() => {
      timerFallback = window.setTimeout(liberar, 48);
    });

    return () => {
      cancelado = true;
      lcpObserver?.disconnect();
      window.cancelAnimationFrame(raf1);
      window.cancelAnimationFrame(raf2);
      window.clearTimeout(timerFallback);
    };
  }, [podeAnimar]);

  const modoAnimadoAtivo = podeAnimar && animacaoPronta;

  const seguradoraAtiva: SeguradoraResumo | null = useMemo(
    () => seguradorasHome.find((seg) => seg.id === selecionadaId) ?? null,
    [selecionadaId],
  );

  const abrirPainel = useCallback((id: string, gatilho: HTMLElement) => {
    gatilhoRef.current = gatilho;
    setSelecionadaId(id);
  }, []);

  const fecharPainel = useCallback(() => {
    setSelecionadaId(null);
  }, []);

  return (
    <section
      aria-labelledby="hero-title"
      className="secao-escura relative overflow-hidden border-b border-linha"
    >
      {/* Profundidade arquitetônica discreta sem neon */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_58%_54%_at_74%_48%,rgba(212,167,44,0.11)_0%,transparent_72%)]"
      />

      <div className="wrap relative grid gap-8 pb-10 pt-8 sm:pt-12 lg:min-h-[calc(100svh-5rem)] lg:grid-cols-[minmax(0,1.08fr)_minmax(0,0.92fr)] lg:items-center lg:gap-10 lg:py-10">
        <div>
          <h1 id="hero-title" className="t-display max-w-[18ch] text-tinta">
            {site.headline}
          </h1>

          <p className="t-lead mt-5 max-w-[52ch]">
            A gente cadastra sua corretora em 14 seguradoras parceiras e acompanha cotação,
            negociação e riscos especiais. Sem custo e sem produção mínima.
          </p>

          <div className="mt-7 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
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

          <dl className="mt-8 grid max-w-xl grid-cols-2 gap-6 border-t border-linha pt-5 sm:grid-cols-3">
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

          <p className="mt-5 text-[0.9375rem] text-tinta-2">
            Já é parceira?{" "}
            <Link href="/contato?perfil=parceira" className="link">
              Fale com a equipe
            </Link>
          </p>
        </div>

        {/* Constelação interativa: 650+ corretoras -> Schmid -> 14 seguradoras */}
        <div>
          <div
            data-rede-viva={modoAnimadoAtivo ? "animada" : "estatica"}
            className="mx-auto w-full max-w-[440px] lg:max-w-[540px]"
          >
            <span className="sr-only">
              Constelação interativa da rede Schmid conectando mais de 650 corretoras parceiras às
              14 seguradoras com a Schmid no centro. Selecione qualquer seguradora para falar com o
              especialista responsável.
            </span>

            {/* Contêiner pré-dimensionado (aspect-square) integrado ao fundo para CLS = 0 */}
            <div className="relative aspect-square w-full overflow-hidden rounded-full bg-[radial-gradient(circle_at_50%_50%,rgba(24,35,58,0.58)_0%,rgba(10,14,23,0.18)_62%,transparent_76%)] p-1 sm:p-2">
              {modoAnimadoAtivo ? (
                <ConstelacaoAnimada
                  seguradoraDestaque={seguradoraDestaque}
                  aoDestacar={setSeguradoraDestaque}
                  aoSelecionar={abrirPainel}
                  painelAberto={selecionadaId !== null}
                />
              ) : (
                <ConstelacaoEstatica
                  seguradoraDestaque={seguradoraDestaque}
                  aoDestacar={setSeguradoraDestaque}
                  aoSelecionar={abrirPainel}
                  deferidoParaAnimacao={podeAnimar && !animacaoPronta}
                />
              )}
            </div>

            {/* Barra de legenda / inspeção de especialista com altura reservada (zero CLS) */}
            <div
              aria-live="polite"
              data-constelacao-status
              className="mt-2 flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-sm border border-linha/50 bg-superficie/45 px-3.5 py-2 text-xs text-tinta-2 backdrop-blur-xs"
            >
              {seguradoraDestaque ? (
                <>
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                    <span className="font-semibold text-acao">
                      {seguradoraDestaque.seguradora.nome}
                    </span>
                    <span aria-hidden="true" className="text-linha">
                      ·
                    </span>
                    <span className="text-tinta">
                      {seguradoraDestaque.rotuloEspecialista}:{" "}
                      <strong className="font-medium text-tinta">
                        {seguradoraDestaque.especialistasTexto}
                      </strong>
                    </span>
                  </span>
                  <span className="text-tinta-suave">Clique para abrir o contato</span>
                </>
              ) : (
                <>
                  <span className="flex items-center gap-3.5">
                    <span className="inline-flex items-center gap-1.5">
                      <span aria-hidden="true" className="size-2 rounded-full bg-tinta-2/75" />
                      650+ corretoras
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span aria-hidden="true" className="size-2 rounded-full bg-acao" />
                      14 seguradoras
                    </span>
                  </span>
                  <span className="text-tinta-suave">Selecione uma logo para ver o especialista</span>
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {selecionadaId !== null || painelCarregado ? (
        <PainelSeguradora
          seguradora={seguradoraAtiva}
          aoFechar={fecharPainel}
          gatilhoRef={gatilhoRef}
        />
      ) : null}
    </section>
  );
}
