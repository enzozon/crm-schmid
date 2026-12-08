import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { CtaLabel } from "@/components/content/cta-label";
import { Steps } from "@/components/content/steps";
import { Button } from "@/components/ui/button";
import { contactChannels, mailto, primaryCta } from "@/data/site";
import { brokerKnowledge } from "@/data/broker-knowledge";
import { partnershipBenefits } from "@/data/partnership";

export const metadata: Metadata = {
  title: "Parceria para corretoras de seguros em Vitória (ES) e todo Brasil",
  description: "Cadastre sua corretora nas seguradoras parceiras da Schmid e conte com apoio em cotação, negociação e riscos especiais. Guias para começar.",
  alternates: { canonical: "/corretores" },
};

export default function CorretoresPage() {
  return <>
    <PageHero title="Parceria para corretoras de seguros" description="A Schmid abre o acesso a 14 seguradoras e apoia a corretora na cotação, na negociação e nos riscos especiais."
      aside={<div className="photo-frame relative aspect-[958/702]"><Image src="/about/encontro-setor.webp" alt="Participantes reunidos em um encontro profissional" fill priority sizes="(min-width: 1024px) 400px, calc(100vw - 2.5rem)" className="object-cover" /></div>}>
      <Button asChild size="lg"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /><ArrowRight aria-hidden="true" className="size-5" /></Link></Button>
      <Button asChild size="lg" variant="outline"><Link href="#guias">Ler os guias</Link></Button>
    </PageHero>

    <section aria-labelledby="inclui" className="section">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="inclui" title="O que a parceria inclui" /></div>
        <ul className="grid gap-x-8 border-t border-line sm:grid-cols-2 lg:col-span-8">
          {partnershipBenefits.map(item => <li key={item.title} className="border-b border-line py-8">
            <h3 className="t-h3">{item.title}</h3>
            <p className="t-body mt-2">{item.description}</p>
          </li>)}
        </ul>
      </div>
    </section>

    <section aria-labelledby="como-funciona" className="section bg-mist">
      <div className="wrap">
        <SectionHeading id="como-funciona" title="Como funciona a parceria" description="O cadastro é um formulário só, dividido em etapas." />
        <div className="mt-10"><Steps /></div>
      </div>
    </section>

    <section id="guias" aria-labelledby="guias-titulo" className="section">
      <div className="wrap">
        <SectionHeading id="guias-titulo" title="Guias para corretoras" description="Os primeiros passos para cotar, consultar seguradoras e começar a parceria." />
        <div className="mt-12 grid gap-12 lg:grid-cols-3 lg:gap-8">
          {brokerKnowledge.map(article => <article id={article.id} key={article.id} aria-labelledby={`${article.id}-titulo`} className="border-t-2 border-ink pt-6">
            <h3 id={`${article.id}-titulo`} className="t-h3">{article.title}</h3>
            <p className="t-body mt-2">{article.summary}</p>
            <ol className="mt-5 list-decimal space-y-3 pl-5 text-base leading-7 text-ink-2 marker:font-semibold marker:text-ink">{article.steps.map(step => <li key={step}>{step}</li>)}</ol>
            <Link href={article.href} className="link mt-6 inline-flex min-h-11 items-center">{article.action}</Link>
          </article>)}
        </div>
      </div>
    </section>

    <section aria-labelledby="emails" className="section border-t border-line">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="emails" title="E-mails da equipe" description="Escreva para o canal certo e a demanda chega à pessoa responsável." /></div>
        <ul className="grid gap-8 sm:grid-cols-2 lg:col-span-8">
          {contactChannels.map(channel => <li key={channel.email} className="border-t border-line pt-6">
            <h3 className="t-h3">{channel.title}</h3>
            <a className="link mt-3 inline-flex min-h-11 items-center break-all" href={mailto(channel.email, channel.subject)}>{channel.email}</a>
          </li>)}
        </ul>
      </div>
    </section>

    <CtaBand title="Cadastre a sua corretora" description="Tenha à mão o CNPJ, a SUSEP e os documentos em PDF. Já é parceira e tem uma demanda? Fale com a equipe." href={primaryCta.href} label={primaryCta.label} shortLabel={primaryCta.shortLabel} secondary={{ href: "/contato?perfil=parceira", label: "Falar com a equipe" }} />
  </>;
}
