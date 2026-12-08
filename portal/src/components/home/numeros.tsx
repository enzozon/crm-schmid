"use client";

import { Contador } from "@/components/fx/contador";
import { Revelar } from "@/components/fx/revelar";
import { seguradorasHome } from "@/data/seguradoras-ramos";
import { site } from "@/data/site";
import { founder } from "@/data/team";

const TOTAL_CORRETORAS = Number(founder.bio.match(/(\d+)\s+corretoras/)?.[1] ?? 650);
const TOTAL_SEGURADORAS = seguradorasHome.length;

const METRICAS = [
  {
    id: "corretoras",
    rotulo: "Corretoras na rede",
    ate: TOTAL_CORRETORAS,
    sufixo: "+",
    descricao: `Acompanhadas a partir de ${site.city} (${site.region}) para todo o Brasil.`,
  },
  {
    id: "seguradoras",
    rotulo: "Seguradoras parceiras",
    ate: TOTAL_SEGURADORAS,
    sufixo: "",
    descricao: "Credenciamento único, sem mensalidade nem produção mínima.",
  },
  {
    id: "retorno",
    rotulo: "Prazo de retorno",
    ate: 1,
    sufixo: " dia útil",
    descricao: "Conferência de documentos em PDF e encaminhamento pela equipe.",
  },
] as const;

export function Numeros() {
  return (
    <section
      aria-labelledby="numeros"
      className="section border-b border-linha bg-superficie text-tinta"
    >
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:items-start lg:gap-8">
        <div className="lg:col-span-4">
          <h2 id="numeros" className="t-h2 max-w-[16ch] text-tinta">
            Números da operação Schmid
          </h2>
          <p className="t-body mt-4 max-w-[38ch]">
            Operação sediada em {site.city} ({site.region}) desde 2022, com atendimento comercial
            por carteira e suporte direto às corretoras parceiras.
          </p>
        </div>

        <ul className="grid grid-cols-1 divide-y divide-linha border-y border-linha md:grid-cols-3 md:divide-x md:divide-y-0 lg:col-span-8">
          {METRICAS.map((metrica, indice) => (
            <Revelar
              key={metrica.id}
              as="li"
              atraso={indice * 0.05}
              className="min-w-0 py-7 first:pt-6 last:pb-6 md:px-7 md:py-2 md:first:pl-0 md:first:pt-2 md:last:pr-0 md:last:pb-2"
            >
              <div data-numero-card={metrica.id} className="flex h-full flex-col justify-between gap-4">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.08em] text-dourado">
                    {metrica.rotulo}
                  </p>
                  <p className="mt-3 font-display text-[clamp(2.5rem,1.9rem+2.2vw,3.5rem)] font-bold leading-[1.04] tracking-[-0.03em] text-tinta">
                    <Contador ate={metrica.ate} sufixo={metrica.sufixo} />
                  </p>
                </div>
                <p className="text-sm leading-relaxed text-tinta-2">
                  {metrica.descricao}
                </p>
              </div>
            </Revelar>
          ))}
        </ul>
      </div>
    </section>
  );
}
