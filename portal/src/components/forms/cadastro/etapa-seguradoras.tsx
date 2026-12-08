"use client";

import { useMemo, useState, type RefObject } from "react";
import { ArrowLeft, ArrowRight, Building2, Check } from "lucide-react";
import { BorderBeam } from "@/components/fx/border-beam";
import { Button } from "@/components/ui/button";
import { partnerLogos } from "@/data/partners";
import {
  FILTRO_RAMOS_ATIVO,
  ramosPorSeguradora,
  resolverSeguradoraId,
} from "@/data/seguradoras-ramos";
import type { SeguradoraPublica } from "@/lib/publico";
import { cn } from "@/lib/utils";
import { Aviso, describedBy, FieldError, hintClass, type Errors } from "./comum";

export interface EtapaSeguradorasProps {
  tituloRef: RefObject<HTMLHeadingElement | null>;
  catalogo: SeguradoraPublica[] | null;
  erroCatalogo: boolean;
  mensagemForaDoAr: string;
  escolhidas: string[];
  errors: Errors;
  aoRecarregarCatalogo: () => void;
  aoAlternarSeguradora: (seguradora: string) => void;
  aoSelecionarLista: (seguradoras: string[]) => void;
  aoVoltar: () => void;
  aoAvancar: () => void;
}

export function EtapaSeguradoras({
  tituloRef,
  catalogo,
  erroCatalogo,
  mensagemForaDoAr,
  escolhidas,
  errors,
  aoRecarregarCatalogo,
  aoAlternarSeguradora,
  aoSelecionarLista,
  aoVoltar,
  aoAvancar,
}: EtapaSeguradorasProps) {
  const [ramoAtivo, setRamoAtivo] = useState<string | null>(null);

  const itensComMetadados = useMemo(() => {
    return (catalogo ?? []).map((s) => {
      const id = resolverSeguradoraId(s.seguradora) ?? resolverSeguradoraId(s.nome);
      const logo = id ? partnerLogos[id] : null;
      const infoRamos = id ? ramosPorSeguradora[id] : null;
      const ramos = infoRamos?.ramos ?? [];
      return { item: s, id, logo, ramos };
    });
  }, [catalogo]);

  const todosRamos = useMemo(() => {
    if (!FILTRO_RAMOS_ATIVO) return [] as string[];
    const set = new Set<string>();
    for (const entry of itensComMetadados) {
      for (const r of entry.ramos) set.add(r);
    }
    return [...set].sort((a, b) => a.localeCompare(b, "pt-BR"));
  }, [itensComMetadados]);

  const itensVisiveis = useMemo(() => {
    if (!FILTRO_RAMOS_ATIVO || !ramoAtivo) return itensComMetadados;
    return itensComMetadados.filter((entry) => entry.ramos.includes(ramoAtivo));
  }, [itensComMetadados, ramoAtivo]);

  function selecionarDesteRamo() {
    if (!FILTRO_RAMOS_ATIVO || !ramoAtivo) return;
    const codigos = itensVisiveis.map((entry) => entry.item.seguradora);
    const uniaoEscolhidas = [...new Set([...escolhidas, ...codigos])];
    aoSelecionarLista(uniaoEscolhidas);
  }

  return (
    <section id="etapa-seguradoras" aria-labelledby="etapa-seguradoras-titulo" className="space-y-6">
      <div className="space-y-2">
        <h2
          ref={tituloRef}
          tabIndex={-1}
          id="etapa-seguradoras-titulo"
          className="t-h2 scroll-mt-36 text-tinta outline-none"
        >
          <span className="sr-only">Etapa 2 de 5 — </span>Escolha as seguradoras
        </h2>
        <p id="seguradoras-hint" className="t-body max-w-[58ch]">
          Marque apenas as seguradoras em que deseja se cadastrar agora. Os campos e documentos das próximas etapas mudam conforme a sua escolha.
        </p>
      </div>

      {catalogo === null ? (
        erroCatalogo ? (
          <div className="space-y-3">
            <Aviso tom="erro">{mensagemForaDoAr}</Aviso>
            <Button type="button" variant="outline" onClick={aoRecarregarCatalogo}>
              Tentar de novo
            </Button>
          </div>
        ) : (
          <p role="status" className={hintClass}>
            Carregando as seguradoras…
          </p>
        )
      ) : (
        <div
          role="group"
          aria-labelledby="etapa-seguradoras-titulo"
          aria-describedby={describedBy("seguradoras-hint", errors.seguradoras && "seguradoras-erro")}
          className="space-y-4"
        >
          {/* Contador de selecionadas (nunca há "selecionar todas") */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="font-medium tabular-nums text-tinta-2">
              {escolhidas.length === 0
                ? "Nenhuma seguradora selecionada"
                : escolhidas.length === 1
                  ? "1 seguradora selecionada"
                  : `${escolhidas.length} seguradoras selecionadas`}
            </span>
          </div>

          {/* Filtro por ramo pronto atrás de FILTRO_RAMOS_ATIVO (hoje false, decisão Q21) */}
          {FILTRO_RAMOS_ATIVO && todosRamos.length > 0 && (
            <div className="space-y-3 rounded-xs border border-linha bg-fundo p-4">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setRamoAtivo(null)}
                  aria-pressed={ramoAtivo === null}
                  className={cn(
                    "min-h-9 cursor-pointer rounded-xs border px-3 text-xs font-medium transition-colors",
                    ramoAtivo === null
                      ? "border-acao bg-acao text-acao-tinta"
                      : "border-linha bg-superficie text-tinta-2 hover:border-dourado/60",
                  )}
                >
                  Todos os ramos
                </button>
                {todosRamos.map((ramo) => (
                  <button
                    key={ramo}
                    type="button"
                    onClick={() => setRamoAtivo(ramo)}
                    aria-pressed={ramoAtivo === ramo}
                    className={cn(
                      "min-h-9 cursor-pointer rounded-xs border px-3 text-xs font-medium transition-colors",
                      ramoAtivo === ramo
                        ? "border-acao bg-acao text-acao-tinta"
                        : "border-linha bg-superficie text-tinta-2 hover:border-dourado/60",
                    )}
                  >
                    {ramo}
                  </button>
                ))}
              </div>
              {ramoAtivo && (
                <Button type="button" variant="outline" size="sm" onClick={selecionarDesteRamo}>
                  Selecionar as deste ramo
                </Button>
              )}
            </div>
          )}

          {/* Grid de cards interativos com logo e BorderBeam */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {itensVisiveis.map(({ item: s, logo, ramos }) => {
              const selecionada = escolhidas.includes(s.seguradora);
              return (
                <button
                  key={s.seguradora}
                  type="button"
                  role="checkbox"
                  aria-checked={selecionada}
                  data-seguradora-card={s.seguradora}
                  onClick={() => aoAlternarSeguradora(s.seguradora)}
                  className={cn(
                    "group relative flex min-h-24 w-full cursor-pointer flex-col justify-between gap-3 overflow-hidden rounded-xs border p-4 text-left transition-[border-color,background-color,transform,box-shadow] duration-200 ease-out active:scale-[0.98]",
                    selecionada
                      ? "border-dourado bg-fundo shadow-[0_14px_30px_-22px_rgba(252,196,0,0.45)]"
                      : "border-linha bg-fundo/80 hover:border-dourado/60 hover:bg-fundo",
                  )}
                >
                  <BorderBeam ativo={selecionada} duracao={6} />

                  <div className="relative z-10 flex w-full items-start justify-between gap-3">
                    {logo ? (
                      <span className="inline-flex h-10 w-24 shrink-0 items-center justify-center rounded-xs bg-white px-2.5 py-1.5">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={logo}
                          alt=""
                          aria-hidden="true"
                          width={88}
                          height={28}
                          loading="lazy"
                          className="max-h-7 w-auto object-contain"
                        />
                      </span>
                    ) : (
                      <span
                        aria-hidden="true"
                        className="inline-flex size-10 shrink-0 items-center justify-center rounded-xs border border-linha bg-superficie text-dourado"
                      >
                        <Building2 className="size-5" />
                      </span>
                    )}

                    <span
                      aria-hidden="true"
                      className={cn(
                        "grid size-6 shrink-0 place-items-center rounded-xs border transition-colors duration-150",
                        selecionada
                          ? "border-acao bg-acao text-acao-tinta"
                          : "border-campo/70 bg-superficie text-transparent group-hover:border-dourado/70",
                      )}
                    >
                      <Check className="size-3.5" strokeWidth={2.75} />
                    </span>
                  </div>

                  <div className="relative z-10 space-y-1.5">
                    <span className="block text-[0.9375rem] font-semibold leading-snug text-tinta">
                      {s.nome}
                    </span>

                    {FILTRO_RAMOS_ATIVO && ramos.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {ramos.slice(0, 3).map((ramo) => (
                          <span
                            key={ramo}
                            className="rounded-xs border border-linha bg-superficie px-1.5 py-0.5 text-[11px] text-tinta-2"
                          >
                            {ramo}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          <FieldError name="seguradoras" />
        </div>
      )}

      <div className="flex flex-col-reverse gap-3 border-t border-linha pt-6 sm:flex-row sm:items-center sm:justify-between">
        <Button type="button" variant="outline" onClick={aoVoltar} className="w-full sm:w-auto">
          <ArrowLeft aria-hidden="true" className="size-4" />
          Voltar
        </Button>
        <Button
          type="button"
          size="lg"
          onClick={aoAvancar}
          disabled={catalogo === null}
          className="w-full sm:w-auto"
        >
          Continuar
          <ArrowRight aria-hidden="true" className="size-5" />
        </Button>
      </div>
    </section>
  );
}
