import type { Metadata } from "next";
import Link from "next/link";
import { AberturaRede } from "@/components/home/abertura-rede";
import { BentoBeneficios } from "@/components/home/bento-beneficios";
import { DemoCadastro } from "@/components/home/demo-cadastro";
import { FaixaSeguradoras } from "@/components/home/faixa-seguradoras";
import { Numeros } from "@/components/home/numeros";
import { VitrineEquipe } from "@/components/home/vitrine-equipe";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { TestimonialsSection } from "@/components/content/testimonials-section";
import { Faq } from "@/components/content/faq";
import { partnershipFaq } from "@/data/partnership";
import { primaryCta, site } from "@/data/site";

export const metadata: Metadata = {
  title: { absolute: `${site.headline} | Schmid` },
  description: site.description,
  openGraph: {
    title: `${site.headline} | Schmid`,
    description: site.description,
  },
  alternates: { canonical: "/" },
};

const faqJsonLd = {
  "@context": "https://schema.org",
  "@type": "FAQPage",
  mainEntity: partnershipFaq.map(item => ({
    "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer },
  })),
};

export default function Home() {
  return <>
    <AberturaRede />

    <DemoCadastro />

    <BentoBeneficios />

    <FaixaSeguradoras />

    <VitrineEquipe />

    <Numeros />

    <TestimonialsSection />

    <section aria-labelledby="perguntas" className="section bg-fundo">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4">
          <SectionHeading id="perguntas" title="Perguntas frequentes" description="O que as corretoras perguntam antes de começar o cadastro." />
          <Link href="/assessoria-de-seguros-vitoria-es" className="link mt-6 inline-flex min-h-11 items-center">Como funciona a assessoria de seguros em Vitória (ES)</Link>
        </div>
        <div className="lg:col-span-8"><Faq items={partnershipFaq} /></div>
      </div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }} />
    </section>

    <CtaBand title="Cadastre a sua corretora" description="Escolha as seguradoras de interesse e anexe os documentos em PDF. A equipe da Schmid acompanha o credenciamento." href={primaryCta.href} label={primaryCta.label} shortLabel={primaryCta.shortLabel} secondary={{ href: "/contato?perfil=cliente", label: "Preciso de um seguro" }} />
  </>;
}
