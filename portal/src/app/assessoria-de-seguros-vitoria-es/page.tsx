import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { CtaLabel } from "@/components/content/cta-label";
import { Faq } from "@/components/content/faq";
import { Button } from "@/components/ui/button";
import { assessoriaVitoria, comoFunciona, faqVitoria, oQueFaz } from "@/data/assessoria-vitoria";
import { seguradorasHome } from "@/data/seguradoras-ramos";
import { primaryCta, site } from "@/data/site";

export const metadata: Metadata = {
  title: assessoriaVitoria.title,
  description: assessoriaVitoria.description,
  openGraph: {
    type: "website",
    locale: "pt_BR",
    siteName: site.name,
    url: assessoriaVitoria.path,
    title: `${assessoriaVitoria.title} | Schmid`,
    description: assessoriaVitoria.description,
    images: [{ url: "/og.jpg", width: 1200, height: 630, alt: "Equipe da Schmid Assessoria de Seguros no escritório em Vitória" }],
  },
  alternates: { canonical: assessoriaVitoria.path },
};

const faqJsonLd = {
  "@context": "https://schema.org",
  "@type": "FAQPage",
  mainEntity: faqVitoria.map(item => ({
    "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer },
  })),
};

export default function AssessoriaVitoriaPage() {
  return <>
    <PageHero title="Assessoria de seguros em Vitória (ES)" description="A Schmid Assessoria de Seguros fica no Centro de Vitória e conecta corretoras do Espírito Santo e de todo o Brasil a 14 seguradoras parceiras.">
      <Button asChild size="lg"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /><ArrowRight aria-hidden="true" className="size-5" /></Link></Button>
      <Button asChild size="lg" variant="outline"><Link href="#perguntas-vitoria">Perguntas frequentes</Link></Button>
    </PageHero>

    <section aria-labelledby="o-que-faz" className="section">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="o-que-faz" title="O que a assessoria faz pela corretora" description="A corretora continua dona do cliente. A Schmid cuida do acesso às seguradoras e do apoio comercial." /></div>
        <ul className="grid gap-x-8 border-t border-line sm:grid-cols-2 lg:col-span-8">
          {oQueFaz.map(item => <li key={item.title} className="border-b border-line py-8">
            <h3 className="t-h3">{item.title}</h3>
            <p className="t-body mt-2">{item.description}</p>
          </li>)}
        </ul>
      </div>
    </section>

    <section aria-labelledby="seguradoras-vitoria" className="section bg-mist">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="seguradoras-vitoria" title="Seguradoras parceiras" description="As corretoras escolhem, no mesmo cadastro, em quais delas querem trabalhar." /></div>
        <div className="lg:col-span-8">
          <ul className="grid grid-cols-2 gap-x-8 border-t border-line sm:grid-cols-3">
            {seguradorasHome.map(s => <li key={s.id} className="border-b border-line py-4 font-semibold text-ink">{s.nome}</li>)}
          </ul>
          <Link href="/seguradoras" className="link mt-6 inline-flex min-h-11 items-center">Ver ramos e produtos de cada seguradora</Link>
        </div>
      </div>
    </section>

    <section aria-labelledby="cadastro-vitoria" className="section">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="cadastro-vitoria" title="Como funciona o cadastro" description="Um formulário on-line, dividido em etapas." /></div>
        <ol className="list-decimal space-y-4 pl-5 text-base leading-7 text-ink-2 marker:font-semibold marker:text-ink lg:col-span-8">
          {comoFunciona.map(passo => <li key={passo}>{passo}</li>)}
        </ol>
      </div>
    </section>

    <section aria-labelledby="regiao" className="section border-t border-line">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="regiao" title="Região atendida" /></div>
        <div className="t-body space-y-4 lg:col-span-8">
          <p>O escritório fica na {site.address}.</p>
          <p>O cadastro e o atendimento são on-line, então a parceria vale para corretoras de todo o Espírito Santo e de outros estados do Brasil.</p>
          <a href={site.mapsUrl} target="_blank" rel="noopener noreferrer" className="link inline-flex min-h-11 items-center">Ver o escritório no mapa<span className="sr-only"> (abre em nova aba)</span></a>
        </div>
      </div>
    </section>

    <section id="perguntas-vitoria" aria-labelledby="perguntas-vitoria-titulo" className="section bg-fundo">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="perguntas-vitoria-titulo" title="Perguntas frequentes" description="Dúvidas comuns de corretoras sobre a assessoria de seguros." /></div>
        <div className="lg:col-span-8"><Faq items={faqVitoria} /></div>
      </div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }} />
    </section>

    <CtaBand title="Cadastre a sua corretora" description="Tenha à mão o CNPJ, a SUSEP e os documentos em PDF." href={primaryCta.href} label={primaryCta.label} shortLabel={primaryCta.shortLabel} secondary={{ href: "/contato?perfil=parceira", label: "Falar com a equipe" }} />
  </>;
}
