"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight, Building2, Check, FileCheck2, MapPin, Pause, Play, RotateCcw, ShieldCheck } from "lucide-react";
import { BorderBeam } from "@/components/fx/border-beam";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { Button } from "@/components/ui/button";
import { primaryCta } from "@/data/site";
import { cn } from "@/lib/utils";

/** Dados 100% fictícios usados exclusivamente na demonstração ilustrativa do cadastro. */
export const DEMO_CORRETORA = {
  cnpj: "12.345.678/0001-95",
  razaoSocial: "HORIZONTE SUL CORRETORA DE SEGUROS LTDA",
  susep: "202098765",
  situacao: "Ativa na Receita Federal",
  enderecoLinha1: "Av. Central, 450, Sala 602",
  enderecoLinha2: "Centro · Vitória/ES · CEP 29010-000",
  seguradorasExemplo: ["Zurich", "Bradesco", "Mapfre", "AXA"],
} as const;

type FaseDemo = "digitando" | "consultando" | "pronto";

const PASSOS_CADASTRO = [
  {
    numero: "1",
    titulo: "Consulta automática por CNPJ e CEP",
    texto: "Razão social, SUSEP e endereço aparecem preenchidos para você só conferir.",
  },
  {
    numero: "2",
    titulo: "Escolha as seguradoras de interesse",
    texto: "Os campos e documentos mudam conforme a combinação que você marcar.",
  },
  {
    numero: "3",
    titulo: "Anexe os documentos na hora ou depois",
    texto: "Se faltar algum PDF, mandamos um link por e-mail para completar sem recomeçar.",
  },
] as const;

export function DemoCadastro() {
  const { reduzido } = usarMovimento();
  const containerRef = useRef<HTMLDivElement>(null);

  const [iniciou, setIniciou] = useState(false);
  const [pausado, setPausado] = useState(false);
  const [execucao, setExecucao] = useState(0);
  const [letras, setLetras] = useState(DEMO_CORRETORA.cnpj.length);
  const [fase, setFase] = useState<FaseDemo>("pronto");
  const [etapasCard, setEtapasCard] = useState(3);

  // Dispara a animação uma vez quando a seção entra na tela (desligada em movimento reduzido).
  useEffect(() => {
    if (reduzido) return;
    const alvo = containerRef.current;
    if (!alvo || typeof IntersectionObserver !== "function") return;

    const observador = new IntersectionObserver(
      (entradas) => {
        if (entradas[0]?.isIntersecting) {
          setIniciou(true);
          setLetras(0);
          setFase("digitando");
          setEtapasCard(0);
          observador.disconnect();
        }
      },
      { threshold: 0.25 },
    );

    observador.observe(alvo);
    return () => observador.disconnect();
  }, [reduzido]);

  // Motor da sequência: digitação do CNPJ -> consulta -> montagem em cascata do card.
  useEffect(() => {
    if (reduzido || !iniciou || pausado) return;

    if (fase === "digitando") {
      if (letras < DEMO_CORRETORA.cnpj.length) {
        const timer = window.setTimeout(() => {
          setLetras((n) => n + 1);
        }, 55);
        return () => window.clearTimeout(timer);
      }
      const timer = window.setTimeout(() => {
        setFase("consultando");
      }, 260);
      return () => window.clearTimeout(timer);
    }

    if (fase === "consultando") {
      const timer = window.setTimeout(() => {
        setFase("pronto");
        setEtapasCard(1);
      }, 620);
      return () => window.clearTimeout(timer);
    }

    if (fase === "pronto" && etapasCard < 3) {
      const timer = window.setTimeout(() => {
        setEtapasCard((n) => n + 1);
      }, 170);
      return () => window.clearTimeout(timer);
    }
  }, [reduzido, iniciou, pausado, fase, letras, etapasCard, execucao]);

  const cnpjExibido = reduzido ? DEMO_CORRETORA.cnpj : DEMO_CORRETORA.cnpj.slice(0, letras);
  const faseEfetiva: FaseDemo = reduzido ? "pronto" : fase;
  const etapasVisiveis = reduzido ? 3 : etapasCard;

  function reiniciar() {
    if (reduzido) return;
    setIniciou(true);
    setPausado(false);
    setLetras(0);
    setFase("digitando");
    setEtapasCard(0);
    setExecucao((n) => n + 1);
  }

  return (
    <section
      aria-labelledby="demo-cadastro-titulo"
      className="section border-b border-linha bg-fundo text-tinta"
    >
      <div className="wrap grid gap-12 lg:grid-cols-12 lg:items-center lg:gap-10">
        {/* Coluna editorial */}
        <div className="lg:col-span-5">
          <h2 id="demo-cadastro-titulo" className="t-h2 max-w-[16ch] text-tinta">
            Digite o CNPJ. A gente busca o resto.
          </h2>
          <p className="t-body mt-4 max-w-[46ch]">
            Você informa o CNPJ e o cadastro já puxa razão social, SUSEP e endereço para
            conferência. Sem digitar a mesma ficha em cada seguradora.
          </p>

          <ol className="mt-8 space-y-5 border-t border-linha pt-6">
            {PASSOS_CADASTRO.map((passo) => (
              <li key={passo.numero} className="flex gap-4">
                <span
                  aria-hidden="true"
                  className="grid size-7 shrink-0 place-items-center rounded-xs border border-dourado/45 bg-superficie text-xs font-bold tabular-nums text-dourado"
                >
                  {passo.numero}
                </span>
                <div>
                  <h3 className="text-[0.9375rem] font-semibold leading-6 text-tinta">
                    {passo.titulo}
                  </h3>
                  <p className="mt-0.5 text-sm leading-6 text-tinta-2">{passo.texto}</p>
                </div>
              </li>
            ))}
          </ol>

          <div className="mt-8 space-y-3">
            <Button
              asChild
              size="lg"
              className="w-full py-3.5 text-center leading-snug sm:w-auto"
            >
              <Link href={primaryCta.href}>
                {primaryCta.label}
                <ArrowRight aria-hidden="true" className="size-5" />
              </Link>
            </Button>
            <p className="text-sm text-tinta-suave">
              Cerca de 3 minutos. Tenha em mãos o cartão CNPJ e o comprovante bancário.
            </p>
          </div>
        </div>

        {/* Coluna de demonstração interativa do produto */}
        <div ref={containerRef} className="lg:col-span-7">
          <div
            data-demo-cadastro={faseEfetiva}
            className="overflow-hidden rounded-xs border border-linha bg-superficie shadow-[0_20px_50px_-28px_rgba(10,14,23,0.28)]"
          >
            {/* Cabeçalho da janela de demonstração */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-linha bg-superficie-2/60 px-4 py-3 sm:px-6">
              <div className="flex items-center gap-2.5">
                <span className="text-xs font-semibold text-tinta">
                  Etapa 1 de 5 · Consulta do CNPJ
                </span>
                <span
                  data-selo-ilustrativo="true"
                  className="inline-flex items-center rounded-xs border border-dourado/45 bg-dourado/10 px-2 py-0.5 text-[11px] font-semibold tracking-[0.04em] text-dourado"
                >
                  Ilustrativo
                </span>
              </div>

              {!reduzido ? (
                <div className="flex items-center gap-1.5">
                  {faseEfetiva !== "pronto" || etapasVisiveis < 3 ? (
                    <button
                      type="button"
                      onClick={() => setPausado((p) => !p)}
                      aria-label={pausado ? "Retomar demonstração" : "Pausar demonstração"}
                      className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-xs border border-linha bg-fundo px-2.5 text-xs font-medium text-tinta-2 transition-[border-color,color,transform] duration-150 ease-out hover:border-dourado hover:text-tinta active:scale-[0.97]"
                    >
                      {pausado ? (
                        <>
                          <Play aria-hidden="true" className="size-3.5" />
                          Retomar
                        </>
                      ) : (
                        <>
                          <Pause aria-hidden="true" className="size-3.5" />
                          Pausar
                        </>
                      )}
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={reiniciar}
                      className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-xs border border-linha bg-fundo px-2.5 text-xs font-medium text-tinta-2 transition-[border-color,color,transform] duration-150 ease-out hover:border-dourado hover:text-tinta active:scale-[0.97]"
                    >
                      <RotateCcw aria-hidden="true" className="size-3.5" />
                      Rever
                    </button>
                  )}
                </div>
              ) : null}
            </div>

            {/* Corpo da simulação */}
            <div className="space-y-5 p-5 sm:p-6">
              {/* Campo simulado de CNPJ */}
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2 text-xs font-semibold text-tinta-2">
                  <span>CNPJ da corretora (exemplo fictício)</span>
                  <span className="text-tinta-suave">
                    {faseEfetiva === "digitando"
                      ? "Digitando…"
                      : faseEfetiva === "consultando"
                        ? "Consultando bases…"
                        : "Dados preenchidos"}
                  </span>
                </div>

                <div className="flex min-h-12 items-center justify-between gap-2 rounded-xs border border-campo/60 bg-fundo px-3 py-2.5 sm:gap-3 sm:px-4">
                  <span className="whitespace-nowrap text-sm font-medium tracking-[0.01em] tabular-nums text-tinta sm:text-base sm:tracking-[0.02em]">
                    {cnpjExibido || "00.000.000/0000-00"}
                    {!reduzido && faseEfetiva === "digitando" ? (
                      <span
                        aria-hidden="true"
                        className="ml-0.5 inline-block h-4 w-0.5 bg-acao align-middle"
                      />
                    ) : null}
                  </span>

                  <span
                    className={cn(
                      "inline-flex shrink-0 items-center gap-1 rounded-xs px-2 py-1 text-xs font-semibold transition-colors duration-200 sm:gap-1.5 sm:px-2.5",
                      faseEfetiva === "pronto"
                        ? "bg-acao text-acao-tinta"
                        : "border border-linha bg-superficie text-tinta-suave",
                    )}
                  >
                    {faseEfetiva === "pronto" ? (
                      <>
                        <Check aria-hidden="true" className="size-3.5" />
                        Validado
                      </>
                    ) : faseEfetiva === "consultando" ? (
                      "Buscando…"
                    ) : (
                      "CNPJ válido"
                    )}
                  </span>
                </div>

                {/* Indicadores das fontes oficiais consultadas */}
                <div className="flex flex-wrap gap-2 pt-1">
                  {[
                    { nome: "Receita Federal", ativo: faseEfetiva !== "digitando", concluido: faseEfetiva === "pronto" },
                    { nome: "SUSEP", ativo: faseEfetiva !== "digitando", concluido: faseEfetiva === "pronto" },
                    { nome: "CEP", ativo: faseEfetiva === "pronto", concluido: faseEfetiva === "pronto" && etapasVisiveis >= 2 },
                  ].map((fonte) => (
                    <span
                      key={fonte.nome}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-xs border px-2.5 py-1 text-xs font-medium transition-colors duration-200",
                        fonte.concluido
                          ? "border-dourado/45 bg-fundo text-tinta"
                          : fonte.ativo
                            ? "border-linha bg-fundo/80 text-tinta-2"
                            : "border-linha/70 bg-superficie-2/40 text-tinta-suave",
                      )}
                    >
                      <Check
                        aria-hidden="true"
                        className={cn(
                          "size-3.5 transition-opacity duration-200",
                          fonte.concluido ? "text-dourado opacity-100" : "opacity-30",
                        )}
                      />
                      {fonte.nome}
                    </span>
                  ))}
                </div>
              </div>

              {/* Card da corretora que se monta sozinho */}
              <div className="relative overflow-hidden rounded-xs border border-linha bg-fundo p-5">
                <BorderBeam ativo={faseEfetiva === "pronto" && etapasVisiveis >= 3} duracao={7} />

                <div className="relative z-10 space-y-4">
                  {/* Bloco 1: Razão social e situação */}
                  <div
                    className={cn(
                      "transition-[opacity,transform] duration-250 ease-out",
                      etapasVisiveis >= 1 ? "translate-y-0 opacity-100" : "translate-y-1.5 opacity-25",
                    )}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex items-start gap-2.5">
                        <Building2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
                        <div>
                          <p className="text-xs text-tinta-suave">Razão social</p>
                          <p className="mt-0.5 text-sm font-semibold text-tinta sm:text-[0.9375rem]">
                            {DEMO_CORRETORA.razaoSocial}
                          </p>
                        </div>
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-xs border border-linha bg-superficie px-2 py-0.5 text-xs font-medium text-tinta-2">
                        <ShieldCheck aria-hidden="true" className="size-3.5 text-dourado" />
                        {DEMO_CORRETORA.situacao}
                      </span>
                    </div>
                  </div>

                  {/* Bloco 2: SUSEP e endereço */}
                  <div
                    className={cn(
                      "grid gap-4 border-t border-linha pt-4 transition-[opacity,transform] duration-250 ease-out sm:grid-cols-12",
                      etapasVisiveis >= 2 ? "translate-y-0 opacity-100" : "translate-y-1.5 opacity-25",
                    )}
                  >
                    <div className="flex items-start gap-2.5 sm:col-span-4">
                      <FileCheck2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
                      <div>
                        <p className="text-xs text-tinta-suave">Registro SUSEP</p>
                        <p className="mt-0.5 text-sm font-semibold tabular-nums text-tinta">
                          {DEMO_CORRETORA.susep}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-start gap-2.5 sm:col-span-8">
                      <MapPin aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
                      <div>
                        <p className="text-xs text-tinta-suave">Endereço</p>
                        <p className="mt-0.5 text-sm font-medium text-tinta">
                          {DEMO_CORRETORA.enderecoLinha1}
                        </p>
                        <p className="text-xs text-tinta-2">{DEMO_CORRETORA.enderecoLinha2}</p>
                      </div>
                    </div>
                  </div>

                  {/* Bloco 3: Próximo passo (seguradoras) */}
                  <div
                    className={cn(
                      "flex flex-wrap items-center justify-between gap-3 border-t border-linha pt-4 transition-[opacity,transform] duration-250 ease-out",
                      etapasVisiveis >= 3 ? "translate-y-0 opacity-100" : "translate-y-1.5 opacity-25",
                    )}
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="mr-1 text-xs text-tinta-suave">Próxima etapa:</span>
                      {DEMO_CORRETORA.seguradorasExemplo.map((nome) => (
                        <span
                          key={nome}
                          className="rounded-xs border border-linha bg-superficie px-2 py-0.5 text-xs font-medium text-tinta-2"
                        >
                          {nome}
                        </span>
                      ))}
                      <span className="rounded-xs border border-dourado/40 bg-dourado/10 px-2 py-0.5 text-xs font-semibold text-dourado">
                        +10 seguradoras
                      </span>
                    </div>

                    <Link href="/cadastro" className="link text-sm">
                      Começar com seu CNPJ
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
