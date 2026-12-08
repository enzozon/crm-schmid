import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { CtaLabel } from "@/components/content/cta-label";
import { PartnersWall } from "@/components/content/partners-wall";
import { Steps } from "@/components/content/steps";
import { TeamGrid } from "@/components/content/team-grid";
import { TestimonialsSection } from "@/components/content/testimonials-section";
import { Faq } from "@/components/content/faq";
import { featuredPartners } from "@/data/partners";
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
    <section aria-labelledby="hero-title" className="border-b border-line">
      <div className="wrap grid gap-10 pb-12 pt-10 sm:pt-14 lg:grid-cols-12 lg:items-center lg:gap-8 lg:py-20">
        <div className="lg:col-span-7">
          <h1 id="hero-title" className="t-display max-w-[19ch]">{site.headline}</h1>
          <p className="t-lead mt-6 max-w-[52ch]">Cadastre sua corretora nas seguradoras parceiras da Schmid, como Zurich, Mapfre e Bradesco Seguros, e conte com uma equipe que apoia cotação, negociação e riscos especiais.</p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Button asChild size="lg" className="w-full sm:w-auto"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /><ArrowRight aria-hidden="true" className="size-5" /></Link></Button>
            <Button asChild variant="outline" size="lg" className="w-full sm:w-auto"><Link href="/contato?perfil=cliente">Preciso de um seguro</Link></Button>
          </div>
          <dl className="mt-10 grid max-w-xl grid-cols-2 gap-6 border-t border-line pt-6 sm:grid-cols-3">
            <div><dt className="text-sm text-muted">Corretoras parceiras</dt><dd className="font-display mt-1 text-2xl font-bold [font-stretch:92%] sm:text-3xl">Mais de 650</dd></div>
            <div><dt className="text-sm text-muted">Seguradoras parceiras</dt><dd className="font-display mt-1 text-2xl font-bold [font-stretch:92%] sm:text-3xl">{featuredPartners.length}</dd></div>
            <div className="col-span-2 sm:col-span-1"><dt className="text-sm text-muted">Retorno do cadastro</dt><dd className="font-display mt-1 text-2xl font-bold [font-stretch:92%] sm:text-3xl">1 dia útil</dd></div>
          </dl>
          <p className="mt-6 text-[0.9375rem] text-ink-2">Já é parceira? <Link href="/contato?perfil=parceira" className="link">Fale com a equipe</Link></p>
        </div>
        <div className="lg:col-span-5">
          <div className="hero-photo photo-frame relative aspect-[4/3] sm:aspect-[16/10] lg:aspect-[685/860]">
            <Image src="/about/equipe-escritorio.webp" alt="Equipe da Schmid reunida no escritório, diante do letreiro da empresa" fill priority fetchPriority="high" sizes="(min-width: 1024px) 480px, calc(100vw - 2.5rem)" className="object-cover object-[center_45%]" />
          </div>
        </div>
      </div>
    </section>

    <section aria-labelledby="parceiras" className="section">
      <div className="wrap">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <SectionHeading id="parceiras" title={`${featuredPartners.length} seguradoras parceiras`} description="Cada uma tem perfil no diretório da Schmid, com ramos, produtos e o que separar para pedir cotação." />
          <Link href="/seguradoras" className="link inline-flex min-h-11 shrink-0 items-center">Ver o diretório de seguradoras</Link>
        </div>
        <PartnersWall className="mt-10" />
      </div>
    </section>

    <section aria-labelledby="como-funciona" className="section bg-mist">
      <div className="wrap">
        <SectionHeading id="como-funciona" title="Como funciona a parceria" description="O cadastro é um formulário só, dividido em etapas. Tenha à mão o CNPJ, a SUSEP e os documentos em PDF." />
        <div className="mt-10"><Steps /></div>
        <Button asChild size="lg" className="mt-10 w-full sm:w-auto"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /><ArrowRight aria-hidden="true" className="size-5" /></Link></Button>
      </div>
    </section>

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
