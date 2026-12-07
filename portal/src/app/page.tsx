import Image from "next/image";
import Link from "next/link";
import { ArrowRight, ArrowUpRight, Building2, Handshake, ShieldCheck, UsersRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Reveal } from "@/components/content/reveal";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { PartnersMarquee } from "@/components/content/partners-marquee";
import { site, strengths } from "@/data/site";

const audiences = [
  { icon: ShieldCheck, eyebrow: "Para clientes", title: "Proteção começa com uma boa orientação.", description: "Conheça os segmentos em que a Schmid apoia demandas de seguros e encontre o atendimento certo para você.", href: "/seguradoras", action: "Explorar soluções" },
  { icon: Handshake, eyebrow: "Para corretores", title: "Uma parceria para ampliar possibilidades.", description: "Conte com suporte comercial e operacional para acompanhar oportunidades e atender seus clientes.", href: "/corretores", action: "Conhecer a parceria" },
] as const;

export default function Home() {
  return <>
    <section className="relative min-h-[640px] overflow-hidden bg-[#242932] text-white lg:min-h-[690px]">
      <div className="absolute inset-0 hero-grid opacity-40" />
      <div aria-hidden="true" className="absolute right-[-16%] top-[-12%] h-[130%] w-[55%] rotate-[17deg] border-l border-[#D8AF45]/40 bg-gradient-to-r from-[#D8AF45]/[.07] to-transparent lg:right-[-5%] lg:w-[42%]" />
      <div aria-hidden="true" className="absolute right-[4%] top-[8%] hidden h-[85%] w-[34%] border border-[#D8AF45]/35 lg:block">
        <div className="absolute -left-10 top-14 h-[86%] w-[92%] border border-white/10" />
        <Image {...site.logo} alt="" sizes="(min-width: 1280px) 240px, 208px" className="absolute bottom-14 right-10 size-52 object-contain opacity-30 xl:size-60" />
        <span className="absolute left-9 top-9 size-2 bg-[#D8AF45]" />
        <span className="absolute bottom-9 right-9 size-2 border border-[#D8AF45]" />
      </div>
      <div className="container-shell relative flex min-h-[640px] items-center py-20 lg:min-h-[690px]"><div className="max-w-[760px]"><div className="mb-8 flex items-center gap-3"><span className="gold-rule" /><span className="text-xs font-bold uppercase tracking-[0.25em] text-[#D8AF45]">Schmid Assessoria de Seguros</span></div><h1 className="text-[2.8rem] font-semibold leading-[1.1] tracking-[-0.055em] sm:text-6xl lg:text-[4.75rem]">Soluções que <span className="text-[#D8AF45]">protegem.</span><br />Parcerias que fortalecem.</h1><p className="mt-7 max-w-xl text-base leading-8 text-[#c0c7d0] sm:text-lg">Atendimento especializado para quem busca proteção e para profissionais que fazem o mercado de seguros acontecer.</p><div className="mt-10 grid max-w-[700px] gap-3 sm:grid-cols-2"><Button asChild size="lg" className="h-auto min-h-12 justify-between whitespace-normal text-left sm:col-span-2"><Link href="/contato?perfil=cliente">Quero atendimento sobre um seguro <ArrowUpRight className="size-5 shrink-0" /></Link></Button><Button asChild variant="outline" size="lg" className="h-auto min-h-12 justify-between border-white/50 text-left text-white whitespace-normal"><Link href="/contato?perfil=parceira">Sou uma corretora parceira <ArrowUpRight className="size-5 shrink-0" /></Link></Button><Button asChild variant="outline" size="lg" className="h-auto min-h-12 justify-between border-white/50 text-left text-white whitespace-normal"><Link href="/seja-parceiro">Quero ser uma corretora parceira <ArrowUpRight className="size-5 shrink-0" /></Link></Button></div></div></div>
      <div className="absolute bottom-0 left-0 right-0 border-t border-white/10 bg-white/[.035]"><div className="container-shell flex items-center gap-4 py-4 text-[11px] font-semibold uppercase tracking-[.18em] text-[#b9c1cb]"><span className="size-1.5 rounded-full bg-[#D8AF45]" />Vitória, Espírito Santo <span className="ml-auto hidden text-[#D8AF45] sm:inline">Assessoria · Suporte · Proximidade</span></div></div>
    </section>

    <section className="section-pad"><div className="container-shell grid gap-12 lg:grid-cols-[.75fr_1.25fr] lg:gap-24"><Reveal><SectionHeading eyebrow="Quem somos" title="Segurança para avançar. Proximidade para decidir." description="A Schmid Assessoria de Seguros atua no apoio a demandas de seguros, conectando atenção especializada, relacionamento e suporte para clientes e corretores parceiros." /><Button asChild variant="ghost" className="mt-6 px-0 text-[#a47a20] hover:bg-transparent"><Link href="/sobre">Conheça a Schmid <ArrowRight className="size-4" /></Link></Button></Reveal><div className="grid gap-4 sm:grid-cols-2"><Reveal className="flex min-h-64 flex-col justify-between bg-[#F1F2F4] p-7 sm:col-span-2 sm:min-h-52"><Building2 className="size-8 text-[#b48b2e]" /><div><p className="mt-8 text-xs font-bold uppercase tracking-[.17em] text-[#a47a20]">Nossa atuação</p><p className="mt-2 max-w-lg text-xl font-semibold leading-snug tracking-[-.025em]">Uma assessoria que valoriza relações duradouras e atendimento com clareza.</p></div></Reveal><Reveal delay={.08} className="flex min-h-52 flex-col justify-between border border-[#e8e9eb] p-7"><UsersRound className="size-7 text-[#b48b2e]" /><p className="text-lg font-semibold">Foco nas pessoas por trás de cada demanda.</p></Reveal><Reveal delay={.14} className="flex min-h-52 flex-col justify-between border border-[#e8e9eb] p-7"><Handshake className="size-7 text-[#b48b2e]" /><p className="text-lg font-semibold">Parceria para acompanhar cada oportunidade.</p></Reveal></div></div></section>

    <PartnersMarquee />

    <section className="section-pad bg-[#F1F2F4]"><div className="container-shell"><Reveal><SectionHeading eyebrow="Dois caminhos, o mesmo compromisso" title="Como podemos apoiar você?" description="Escolha a jornada que mais combina com o que você procura." /></Reveal><div className="mt-10 grid gap-5 lg:grid-cols-2">{audiences.map((item, index) => <Reveal key={item.href} delay={index * .1}><Link href={item.href} className="group flex h-full min-h-80 flex-col border border-[#e0e2e5] bg-white p-8 transition-all hover:border-[#D8AF45] hover:shadow-xl hover:shadow-[#242932]/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45] sm:p-10"><item.icon className="size-9 text-[#b58d31]" strokeWidth={1.5} /><p className="mt-10 text-xs font-bold uppercase tracking-[.18em] text-[#a47a20]">{item.eyebrow}</p><h3 className="mt-3 max-w-md text-2xl font-semibold leading-tight tracking-[-.035em]">{item.title}</h3><p className="mt-4 max-w-lg text-sm leading-7 text-[#68727d]">{item.description}</p><span className="mt-auto flex items-center gap-2 pt-8 text-sm font-bold text-[#242932]">{item.action}<ArrowUpRight className="size-4 transition-transform group-hover:translate-x-1 group-hover:-translate-y-1" /></span></Link></Reveal>)}</div></div></section>

    <section className="section-pad"><div className="container-shell"><Reveal><SectionHeading eyebrow="O que nos move" title="Uma assessoria presente em cada etapa." description="Organização, cuidado e uma visão ampla do mercado orientam nossa forma de trabalhar." /></Reveal><div className="mt-12 grid gap-8 border-t border-[#dfe2e6] pt-8 md:grid-cols-3">{strengths.map((item, index) => <Reveal key={item.number} delay={index * .08}><div className="flex items-start gap-5"><span className="text-sm font-bold text-[#b58d31]">{item.number}</span><div><h3 className="text-lg font-semibold tracking-[-.025em]">{item.title}</h3><p className="mt-3 text-sm leading-7 text-[#68727d]">{item.description}</p></div></div></Reveal>)}</div></div></section>
    <CtaBand />
  </>;
}
