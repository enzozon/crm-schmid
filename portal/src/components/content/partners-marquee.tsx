import Image from "next/image";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Reveal } from "@/components/content/reveal";
import { SectionHeading } from "@/components/content/section-heading";
import { featuredPartners } from "@/data/partners";

function PartnerLogo({ partner }: { partner: (typeof featuredPartners)[number] }) {
  return <div className="partner-logo-card">
    <Image src={partner.logo} alt={partner.name} width={220} height={110} sizes="(max-width: 640px) 170px, 220px" className="h-[78px] w-[160px] object-contain sm:h-[90px] sm:w-[190px]" />
  </div>;
}

export function PartnersMarquee() {
  return <section id="parceiros" aria-labelledby="partners-heading" className="overflow-hidden border-y border-[#e6e8eb] bg-white py-20 lg:py-24">
    <div className="container-shell"><Reveal><div className="flex flex-col gap-7 lg:flex-row lg:items-end lg:justify-between"><div id="partners-heading"><SectionHeading eyebrow="Conexões que ampliam possibilidades" title="Parcerias no Brasil e no mundo." description="Prestamos serviços para empresas nacionais e internacionais, fortalecendo relações que apoiam a atuação da Schmid e de seus corretores parceiros." /></div><Link href="/seja-parceiro" className="group inline-flex w-fit shrink-0 items-center gap-2 border-b border-[#D8AF45] pb-2 text-sm font-bold text-[#242932] transition-colors hover:text-[#a47a20] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]">Venha fazer parte também <ArrowUpRight className="size-4 transition-transform group-hover:translate-x-1 group-hover:-translate-y-1" /></Link></div></Reveal></div>
    <div className="partner-marquee-window mt-12" aria-label={`Algumas empresas parceiras: ${featuredPartners.map(partner => partner.name).join(", ")}`}>
      <div className="partner-marquee-track">
        <div className="partner-marquee-set">{featuredPartners.map(partner => <PartnerLogo key={partner.name} partner={partner} />)}</div>
        <div className="partner-marquee-set partner-marquee-copy" aria-hidden="true">{featuredPartners.map(partner => <PartnerLogo key={partner.name} partner={partner} />)}</div>
      </div>
    </div>
    <div className="container-shell mt-6"><p className="text-center text-xs font-medium tracking-[.07em] text-[#8a929c]">E muitas outras conexões que seguem crescendo.</p></div>
  </section>;
}
