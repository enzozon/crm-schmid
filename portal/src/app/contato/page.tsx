import type { Metadata } from "next";
import { Suspense } from "react";
import { ArrowUpRight, Mail, MapPin } from "lucide-react";
import { PageHero } from "@/components/content/page-hero";
import { ContactForm } from "@/components/forms/contact-form";
import { contactChannels, mailto, site } from "@/data/site";

export const metadata: Metadata = { title: "Contato e localização", description: "Fale com a Schmid Assessoria de Seguros em Vitória, Espírito Santo. Encontre os canais de atendimento e a localização." };

export default function ContatoPage() {
  return <><PageHero eyebrow="Contato" title="Uma boa conversa é o primeiro passo." description="Selecione seu perfil, conte o que precisa e escolha o canal mais adequado para falar com a Schmid." />
    <section className="section-pad"><div className="container-shell grid gap-14 lg:grid-cols-[1.2fr_.8fr] lg:gap-20"><div><div className="mb-9"><p className="eyebrow">Envie sua mensagem</p><h2 className="mt-4 text-3xl font-semibold tracking-[-.04em]">Como podemos ajudar?</h2><p className="mt-3 text-sm leading-7 text-[#68727d]">O formulário prepara um e-mail no seu dispositivo. Revise e confirme o envio no aplicativo de e-mail.</p></div><Suspense fallback={<p>Carregando formulário...</p>}><ContactForm /></Suspense></div><aside className="space-y-5"><div className="bg-[#F1F2F4] p-7 sm:p-9"><MapPin className="size-7 text-[#b58d31]" /><h2 className="mt-7 text-xl font-semibold">Nosso endereço</h2><address className="mt-3 text-sm not-italic leading-7 text-[#68727d]">{site.address}</address><a href={site.mapsUrl} target="_blank" rel="noopener noreferrer" className="mt-5 inline-flex items-center gap-2 text-sm font-bold text-[#9a721d] hover:text-[#242932] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]">Abrir no Google Maps <ArrowUpRight className="size-4" /></a></div><div className="border border-[#e5e7e9] p-7 sm:p-9"><Mail className="size-7 text-[#b58d31]" /><h2 className="mt-7 text-xl font-semibold">Canais de e-mail</h2><ul className="mt-5 space-y-5">{contactChannels.map(channel => <li key={channel.email}><p className="text-xs font-semibold text-[#818b96]">{channel.title}</p><a className="mt-1 block break-all text-sm font-semibold text-[#242932] underline decoration-[#D8AF45] underline-offset-4 hover:text-[#9a721d] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]" href={mailto(channel.email, channel.subject)}>{channel.email}</a></li>)}</ul></div></aside></div></section>
  </>;
}
