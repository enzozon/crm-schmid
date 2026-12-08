"use client";

import { Check } from "lucide-react";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { cn } from "@/lib/utils";
import { ETAPAS_CADASTRO, type EtapaNumero } from "./comum";

export interface ProgressoProps {
  etapa: EtapaNumero;
  total?: number;
  maiorEtapa?: EtapaNumero;
  aoIrParaEtapa?: (destino: EtapaNumero) => void;
}

export function Progresso({
  etapa,
  total = ETAPAS_CADASTRO.length,
  maiorEtapa = etapa,
  aoIrParaEtapa,
}: ProgressoProps) {
  const { reduzido } = usarMovimento();
  const fracao = Math.max(0, Math.min(1, etapa / total));
  const percentual = Math.round(fracao * 100);
  const etapaAtual = ETAPAS_CADASTRO[etapa - 1];

  return (
    <nav aria-label="Progresso do cadastro" className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm font-semibold tabular-nums text-tinta">
          Etapa {etapa} de {total}
          {etapaAtual ? <span className="font-normal text-tinta-2"> · {etapaAtual.curto}</span> : null}
        </p>
        <span className="text-xs font-medium tabular-nums text-tinta-suave">
          {percentual}%
        </span>
      </div>

      {/* Trilha de progresso contínua animada por transform (GPU) */}
      <div
        role="progressbar"
        aria-label="Progresso do cadastro"
        aria-valuemin={1}
        aria-valuemax={total}
        aria-valuenow={etapa}
        aria-valuetext={`Etapa ${etapa} de ${total}: ${etapaAtual?.titulo ?? ""}`}
        className="h-2 w-full overflow-hidden rounded-full bg-superficie-2"
      >
        <div
          style={{ transform: `scaleX(${fracao})` }}
          className={cn(
            "h-full w-full origin-left rounded-full bg-acao",
            !reduzido && "transition-transform duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]",
          )}
        />
      </div>

      {/* Lista de etapas: no celular mostra indicadores compactos; no desktop mostra nomes completos */}
      <ol className="grid grid-cols-5 gap-1.5 sm:gap-2">
        {ETAPAS_CADASTRO.slice(0, total).map((item) => {
          const concluida = item.numero < etapa;
          const ativa = item.numero === etapa;
          const podeVoltar = Boolean(aoIrParaEtapa) && item.numero < etapa && item.numero <= maiorEtapa;

          const conteudo = (
            <>
              <span
                aria-hidden="true"
                className={cn(
                  "grid size-6 shrink-0 place-items-center rounded-xs text-xs font-bold tabular-nums transition-colors duration-200",
                  ativa
                    ? "bg-acao text-acao-tinta"
                    : concluida
                      ? "border border-dourado/50 bg-dourado/15 text-dourado"
                      : "border border-linha bg-fundo text-tinta-suave",
                )}
              >
                {concluida ? <Check className="size-3.5" strokeWidth={2.5} /> : item.numero}
              </span>
              <span
                className={cn(
                  "hidden truncate text-xs font-medium sm:inline",
                  ativa ? "text-tinta" : concluida ? "text-tinta-2" : "text-tinta-suave",
                )}
              >
                {item.curto}
              </span>
            </>
          );

          return (
            <li key={item.id} aria-current={ativa ? "step" : undefined} className="min-w-0">
              {podeVoltar ? (
                <button
                  type="button"
                  onClick={() => aoIrParaEtapa?.(item.numero)}
                  aria-label={`Ir para etapa ${item.numero}: ${item.curto}`}
                  className="flex min-h-10 w-full cursor-pointer items-center justify-center gap-2 rounded-xs border border-linha/80 bg-fundo px-2 py-1.5 text-left transition-colors duration-150 hover:border-dourado/60 hover:bg-superficie active:scale-[0.98] sm:justify-start sm:px-2.5"
                >
                  {conteudo}
                </button>
              ) : (
                <div
                  className={cn(
                    "flex min-h-10 w-full items-center justify-center gap-2 rounded-xs border px-2 py-1.5 sm:justify-start sm:px-2.5",
                    ativa
                      ? "border-dourado/60 bg-superficie"
                      : "border-transparent bg-superficie/40",
                  )}
                >
                  {conteudo}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
