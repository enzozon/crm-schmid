"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Contador } from "@/components/fx/contador";
import { Revelar } from "@/components/fx/revelar";
import { SpotlightCard } from "@/components/fx/spotlight-card";
import { seguradorasHome } from "@/data/seguradoras-ramos";
import { primaryCta, site } from "@/data/site";
import { founder } from "@/data/team";

const TOTAL_CORRETORAS = Number(founder.bio.match(/(\d+)\s+corretoras/)?.[1] ?? 650);
const TOTAL_SEGURADORAS = seguradorasHome.length;

const METRICAS = [
  {
    id: "corretoras",
    rotulo: "Corretoras na rede",
    ate: TOTAL_CORRETORAS,
    sufixo: "+",
    descricao: `Corretoras parceiras acompanhadas a partir de ${site.city} (${site.region}) para todo o Brasil.`,
  },
  {
    id: "seguradoras",
    rotulo: "Seguradoras parceiras",
    ate: TOTAL_SEGURADORAS,
    sufixo: "",
    descricao: "Acesso às principais seguradoras do mercado em um único cadastro, sem custo nem produção mínima.",
  },
  {
    id: "retorno",
    rotulo: "Prazo de retorno",
    ate: 1,
    sufixo: " dia útil",
    descricao: "Conferência da documentação em PDF e encaminhamento do credenciamento pela equipe da Schmid.",
  },
] as const;

export function Numeros() {
  return (
    <section
      aria-labelledby="numeros"
      className="section border-b border-linha bg-superficie text-tinta"
    >
      <div className="wrap">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <h2 id="numeros" className="t-h2 text-tinta">
              Números da operação Schmid
            </h2>
            <p className="t-body mt-3 max-w-[54ch]">
              {site.description}
            </p>
          </div>
          <Link
            href={primaryCta.href}
            className="link inline-flex min-h-11 shrink-0 items-center gap-1.5"
          >
            <span>{primaryCta.shortLabel}</span>
            <ArrowRight aria-hidden="true" className="size-4" />
          </Link>
        </div>

        <ul className="mt-10 grid grid-cols-1 gap-4 md:grid-cols-3 lg:mt-12 lg:gap-6">
          {METRICAS.map((metrica, indice) => (
            <Revelar key={metrica.id} as="li" atraso={indice * 0.06} className="min-w-0">
              <SpotlightCard
                data-numero-card={metrica.id}
                className="h-full bg-fundo"
              >
                <div className="flex h-full flex-col justify-between gap-5 p-6 sm:p-7">
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-dourado">
                      {metrica.rotulo}
                    </p>
                    <p className="mt-4 font-display text-[clamp(2.5rem,1.9rem+2.4vw,3.75rem)] font-bold leading-[1.05] tracking-[-0.03em] text-tinta">
                      <Contador ate={metrica.ate} sufixo={metrica.sufixo} />
                    </p>
                  </div>
                  <p className="border-t border-linha pt-4 text-sm leading-relaxed text-tinta-2">
                    {metrica.descricao}
                  </p>
                </div>
              </SpotlightCard>
            </Revelar>
          ))}
        </ul>
      </div>
    </section>
  );
}
