import type { Metadata } from "next";
import Link from "next/link";
import { ArrowDown, ArrowUpRight, SearchCheck, MessagesSquare, MoveRight } from "lucide-react";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { InsurerDirectory } from "@/components/content/insurer-directory";
import { CtaBand } from "@/components/content/cta-band";
import { Button } from "@/components/ui/button";
import { Reveal } from "@/components/content/reveal";

export const metadata: Metadata = { title: "Seguradoras", description: "Conheça as seguradoras parceiras, consulte seus ramos de atuação e solicite orientação à Schmid Assessoria." };

export default function SeguradorasPage() {
  return <><PageHero eyebrow="Seguradoras" title="Encontre proteção para o que importa." description="Explore as seguradoras parceiras por ramo, compare exemplos de produtos e fale com a Schmid quando precisar de orientação.">
    <div className="flex flex-wrap gap-3">
      <Button asChild size="lg"><Link href="#seguradoras">Explorar seguradoras <ArrowDown className="size-5" aria-hidden="true" /></Link></Button>
      <Button asChild size="lg" variant="outline"><Link href="/contato?perfil=cliente">Pedir orientação <ArrowUpRight className="size-5" aria-hidden="true" /></Link></Button>
    </div>
  </PageHero>
    <section id="seguradoras" aria-labelledby="seguradoras-heading" className="section-pad scroll-mt-24 border-b border-[#e6e8eb] bg-[#f8f8f9]">
      <div className="container-shell">
        <h2 id="seguradoras-heading" className="text-3xl font-semibold tracking-[-0.045em] sm:text-4xl">Seguradoras parceiras</h2>
        <p className="mt-3 text-[#65707d]">Escolha o tipo de seguro que procura e abra o perfil de uma empresa para ver exemplos e preparar sua cotação.</p>
        <div className="mt-8"><InsurerDirectory /></div>
      </div>
    </section>
    <section className="section-pad bg-[#F1F2F4]"><div className="container-shell grid gap-10 lg:grid-cols-[.85fr_1.15fr] lg:items-center lg:gap-20"><Reveal><SectionHeading eyebrow="Atendimento próximo" title="Você não precisa começar sabendo tudo sobre seguros." description="Conte o que precisa proteger. Nossa equipe pode orientar os próximos passos e direcionar sua solicitação para o canal adequado." /></Reveal><div className="grid gap-4"><Reveal className="flex gap-5 bg-white p-7"><MessagesSquare className="size-7 shrink-0 text-[#b58d31]" /><div><h3 className="font-semibold">Compartilhe sua necessidade</h3><p className="mt-2 text-sm leading-7 text-[#68727d]">Descreva seu contexto pelo formulário ou por e-mail.</p></div></Reveal><Reveal delay={.08} className="flex gap-5 bg-white p-7"><SearchCheck className="size-7 shrink-0 text-[#b58d31]" /><div><h3 className="font-semibold">Receba o direcionamento</h3><p className="mt-2 text-sm leading-7 text-[#68727d]">A equipe avalia a demanda e indica como dar continuidade ao atendimento.</p></div></Reveal><Reveal delay={.16} className="flex gap-5 bg-white p-7"><MoveRight className="size-7 shrink-0 text-[#b58d31]" /><div><h3 className="font-semibold">Siga com clareza</h3><p className="mt-2 text-sm leading-7 text-[#68727d]">Entenda as informações necessárias para a próxima etapa.</p></div></Reveal></div></div></section>
    <CtaBand eyebrow="Fale com a Schmid" title="Vamos entender sua necessidade?" description="Envie sua mensagem para iniciar uma conversa com a equipe." href="/contato?perfil=cliente" label="Solicitar atendimento" />
  </>;
}
