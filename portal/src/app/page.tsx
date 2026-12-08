import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { AberturaRede } from "@/components/home/abertura-rede";
import { DemoCadastro } from "@/components/home/demo-cadastro";
import { FaixaSeguradoras } from "@/components/home/faixa-seguradoras";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { TeamGrid } from "@/components/content/team-grid";
import { TestimonialsSection } from "@/components/content/testimonials-section";
import { Faq } from "@/components/content/faq";
import { partnershipBenefits, partnershipFaq } from "@/data/partnership";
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

    <section aria-labelledby="beneficios" className="section">
      <div className="wrap grid gap-12 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-5">
          <SectionHeading id="beneficios" title="O que a corretora ganha com a Schmid" />
          <div className="photo-frame relative mt-10 hidden aspect-[696/760] lg:block">
            <Image src="/about/reuniao.webp" alt="Reunião da equipe Schmid com corretores em sala de reunião" fill sizes="480px" loading="lazy" className="object-cover object-[center_60%]" />
          </div>
        </div>
        <ul className="border-t border-line lg:col-span-6 lg:col-start-7">
          {partnershipBenefits.map(item => <li key={item.title} className="border-b border-line py-8">
            <h3 className="t-h3">{item.title}</h3>
            <p className="t-body mt-2 max-w-[56ch]">{item.description}</p>
          </li>)}
        </ul>
      </div>
    </section>

    <FaixaSeguradoras />

    <section aria-labelledby="equipe" className="section bg-mist">
      <div className="wrap">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <SectionHeading id="equipe" title="Fale com seu especialista" description="Cada pessoa da equipe cuida de seguradoras específicas. Você sabe com quem fala." />
          <Link href="/sobre#equipe" className="link inline-flex min-h-11 shrink-0 items-center">Ver o que cada um faz</Link>
        </div>
        <div className="mt-12"><TeamGrid /></div>
      </div>
    </section>

    <TestimonialsSection />

    <section aria-labelledby="perguntas" className="section">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4">
          <SectionHeading id="perguntas" title="Perguntas frequentes" description="O que as corretoras perguntam antes de começar o cadastro." />
        </div>
        <div className="lg:col-span-8"><Faq items={partnershipFaq} /></div>
      </div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }} />
    </section>

    <CtaBand title="Cadastre a sua corretora" description="Escolha as seguradoras de interesse e anexe os documentos em PDF. A equipe da Schmid acompanha o credenciamento." href={primaryCta.href} label={primaryCta.label} shortLabel={primaryCta.shortLabel} secondary={{ href: "/contato?perfil=cliente", label: "Preciso de um seguro" }} />
  </>;
}
