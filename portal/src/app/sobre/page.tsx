import type { Metadata } from "next";
import Image from "next/image";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { AboutGallery } from "@/components/content/about-gallery";
import { TeamGrid } from "@/components/content/team-grid";
import { founder } from "@/data/team";
import { primaryCta } from "@/data/site";

export const metadata: Metadata = {
  title: "Sobre a Schmid e a equipe comercial",
  description: "Conheça a Schmid Assessoria de Seguros, em Vitória (ES), o fundador Thiago Schmid e a equipe que atende as corretoras parceiras.",
  alternates: { canonical: "/sobre" },
};

export default function SobrePage() {
  return <>
    <PageHero title="Sobre a Schmid Assessoria de Seguros" description="Assessoria de seguros no Centro de Vitória, dirigida por Thiago Schmid desde 2022. Atende corretoras parceiras e clientes que procuram seguro."
      aside={<div className="photo-frame relative aspect-[953/911]"><Image src="/about/grupo-parceiros.webp" alt="Equipe da Schmid e corretores parceiros reunidos em um encontro profissional" fill priority sizes="(min-width: 1024px) 400px, calc(100vw - 2.5rem)" className="object-cover object-[center_44%]" /></div>} />

    <section aria-labelledby="atuacao" className="section">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4"><SectionHeading id="atuacao" title="Como a Schmid atua" /></div>
        <div className="space-y-5 lg:col-span-7 lg:col-start-6">
          <p className="t-lead">A Schmid atua no apoio a demandas de seguros, com atenção às particularidades de cada situação. Para corretores parceiros, oferece suporte comercial e operacional. Para clientes, um caminho de orientação e atendimento.</p>
          <p className="t-body">A Schmid trabalha com seguradoras parceiras como Mapfre, Zurich, Bradesco Seguros, Ezze, Suhai, Youse, Justos e AXA. Essa rede oferece alternativas para diferentes tipos de seguro e ajuda a equipe a apoiar os corretores conforme a necessidade de cada cliente.</p>
        </div>
      </div>
    </section>

    <section aria-labelledby="fundador" className="section bg-mist">
      <div className="wrap grid gap-10 lg:grid-cols-12 lg:items-center lg:gap-8">
        <div className="photo-frame relative aspect-[578/607] lg:col-span-5">
          <Image src={founder.photo.src} alt={`${founder.name}, ${founder.role.toLowerCase()} da Schmid`} fill loading="lazy" sizes="(min-width: 1024px) 480px, calc(100vw - 2.5rem)" className="object-cover" />
        </div>
        <div className="lg:col-span-6 lg:col-start-7">
          <h2 id="fundador" className="t-h2">{founder.name}</h2>
          <p className="mt-2 text-lg font-medium text-brand-ink">{founder.role}</p>
          <p className="t-lead mt-6">{founder.bio}</p>
        </div>
      </div>
    </section>

    <section id="equipe" aria-labelledby="equipe-titulo" className="section">
      <div className="wrap">
        <SectionHeading id="equipe-titulo" title="Fale com seu especialista" description="Equipe comercial que atende as corretoras parceiras, por carteira e por seguradora." />
        <div className="mt-12"><TeamGrid withBios includeFounder={false} /></div>
      </div>
    </section>

    <section aria-labelledby="escritorio" className="section border-t border-line">
      <div className="wrap">
        <SectionHeading id="escritorio" title="O escritório e os encontros com corretores" />
        <div className="mt-10"><AboutGallery /></div>
      </div>
    </section>

    <CtaBand title="Trabalhe com a equipe da Schmid" description="Cadastre a sua corretora e escolha as seguradoras de interesse." href={primaryCta.href} label={primaryCta.label} shortLabel={primaryCta.shortLabel} secondary={{ href: "/contato", label: "Falar com a Schmid" }} />
  </>;
}
