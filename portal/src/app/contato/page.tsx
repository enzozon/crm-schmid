import type { Metadata } from "next";
import { Suspense } from "react";
import { PageHero } from "@/components/content/page-hero";
import { ContactForm } from "@/components/forms/contact-form";
import { contactChannels, mailto, site } from "@/data/site";

export const metadata: Metadata = {
  title: "Contato e endereço em Vitória (ES)",
  description: "Fale com a Schmid Assessoria de Seguros: formulário para clientes e corretoras, e-mails de cotação e cadastro e endereço no Centro de Vitória (ES).",
  alternates: { canonical: "/contato" },
};

export default function ContatoPage() {
  return <>
    <PageHero title="Fale com a Schmid" description="Escolha o seu perfil, conte o que precisa e o formulário prepara um e-mail para a equipe certa." />
    <section aria-labelledby="formulario" className="section">
      <div className="wrap grid gap-14 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-7">
          <h2 id="formulario" className="t-h2">Mensagem para a equipe</h2>
          <p className="t-body mt-3 max-w-[56ch]">O formulário abre o seu aplicativo de e-mail com a mensagem pronta. Revise e confirme o envio por lá.</p>
          <div className="mt-8"><Suspense fallback={<p className="t-body">Carregando formulário…</p>}><ContactForm /></Suspense></div>
        </div>
        <aside aria-label="Endereço e e-mails" className="space-y-10 lg:col-span-4 lg:col-start-9">
          <div className="border-t-2 border-ink pt-6">
            <h2 className="t-h3">Endereço</h2>
            <address className="t-body mt-3 not-italic">{site.address}</address>
            <a href={site.mapsUrl} target="_blank" rel="noopener noreferrer" className="link mt-3 inline-flex min-h-11 items-center">Abrir no Google Maps<span className="sr-only"> (abre em nova aba)</span></a>
          </div>
          <div className="border-t-2 border-ink pt-6">
            <h2 className="t-h3">E-mails</h2>
            <ul className="mt-4 space-y-5">{contactChannels.map(channel => <li key={channel.email}><p className="text-sm text-muted">{channel.title}</p><a className="link inline-flex min-h-11 items-center break-all" href={mailto(channel.email, channel.subject)}>{channel.email}</a></li>)}</ul>
          </div>
        </aside>
      </div>
    </section>
  </>;
}
