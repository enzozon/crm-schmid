import type { Metadata } from "next";
import Link from "next/link";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { InsurerDirectory } from "@/components/content/insurer-directory";
import { CtaBand } from "@/components/content/cta-band";
import { Button } from "@/components/ui/button";
import { primaryCta } from "@/data/site";

export const metadata: Metadata = {
  title: "Seguradoras parceiras e ramos de seguro",
  description: "Diretório das seguradoras parceiras da Schmid em Vitória (ES): busque por empresa ou ramo, veja exemplos de produtos e peça orientação para a sua cotação.",
  alternates: { canonical: "/seguradoras" },
};

const clientSteps = [
  { title: "Conte o que precisa proteger", description: "Descreva o seu contexto pelo formulário de contato ou por e-mail." },
  { title: "Receba o direcionamento", description: "A equipe avalia a demanda e indica como seguir com o atendimento." },
  { title: "Siga com as informações certas", description: "Você sabe o que separar para a próxima etapa da cotação." },
] as const;

export default function SeguradorasPage() {
  return <>
    <PageHero title="Seguradoras parceiras e ramos de seguro" description="Busque pela empresa ou pelo tipo de seguro, abra o perfil e veja exemplos de produtos e o que separar para pedir cotação.">
      <Button asChild size="lg"><Link href="#diretorio">Buscar seguradora</Link></Button>
      <Button asChild size="lg" variant="outline"><Link href="/contato?perfil=cliente">Pedir orientação</Link></Button>
    </PageHero>

    <section id="diretorio" aria-labelledby="diretorio-titulo" className="section">
      <div className="wrap">
        <SectionHeading id="diretorio-titulo" title="Diretório de seguradoras" description="Escolha o tipo de seguro e abra o perfil de uma empresa para ver exemplos e preparar a cotação." />
        <div className="mt-10"><InsurerDirectory /></div>
      </div>
    </section>

    <section aria-labelledby="atendimento" className="section bg-mist">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-5"><SectionHeading id="atendimento" title="Atendimento para quem procura seguro" description="Você não precisa começar sabendo tudo sobre seguros. Conte o que precisa proteger e a equipe orienta os próximos passos." /></div>
        <ol className="border-t border-line lg:col-span-6 lg:col-start-7">
          {clientSteps.map((step, index) => <li key={step.title} className="flex gap-5 border-b border-line py-7">
            <span aria-hidden="true" className="font-display grid size-10 shrink-0 place-items-center rounded-xs bg-fundo text-lg font-bold text-tinta">{index + 1}</span>
            <div><h3 className="t-h3">{step.title}</h3><p className="t-body mt-1">{step.description}</p></div>
          </li>)}
        </ol>
      </div>
    </section>

    <CtaBand title="Peça orientação sobre o seu seguro" description="Envie a sua mensagem e a equipe da Schmid retorna pelo canal certo." href="/contato?perfil=cliente" label="Pedir orientação" secondary={{ href: primaryCta.href, label: primaryCta.label, shortLabel: primaryCta.shortLabel }} />
  </>;
}
