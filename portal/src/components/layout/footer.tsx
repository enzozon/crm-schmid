import Link from "next/link";
import { Brand } from "@/components/layout/brand";
import { CtaLabel } from "@/components/content/cta-label";
import { contactChannels, navigation, primaryCta, site } from "@/data/site";

export function Footer() {
  return <footer className="secao-escura on-dark border-t border-linha bg-fundo text-tinta">
    <div className="wrap grid gap-12 py-16 md:grid-cols-2 lg:grid-cols-12 lg:gap-8 lg:py-20">
      <div className="lg:col-span-4">
        <Brand light />
        <p className="mt-6 max-w-xs text-[0.9375rem] leading-7 text-on-dark">Assessoria de seguros para corretoras em Vitória (ES) e todo Brasil.</p>
        <Link href={primaryCta.href} className="mt-6 inline-flex min-h-11 items-center font-semibold text-white underline decoration-brand decoration-2 underline-offset-[6px] hover:decoration-4"><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /></Link>
        <ul aria-label="Redes sociais" className="mt-4 flex flex-wrap gap-x-6 gap-y-2">
          {site.social.map(item => <li key={item.href}>
            <a href={item.href} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-10 items-center text-[0.9375rem] text-on-dark underline decoration-white/30 underline-offset-4 transition-colors hover:text-white hover:decoration-brand">{item.label}<span className="sr-only"> (abre em nova aba)</span></a>
          </li>)}
        </ul>
      </div>
      <div className="lg:col-span-2">
        <h2 className="text-sm font-semibold text-white">Páginas</h2>
        <ul className="mt-4">{[...navigation, { label: "Assessoria em Vitória (ES)", href: "/assessoria-de-seguros-vitoria-es" }].map(item => <li key={item.href}><Link href={item.href} className="inline-flex min-h-10 items-center text-[0.9375rem] text-on-dark transition-colors hover:text-white">{item.label}</Link></li>)}</ul>
      </div>
      <div className="lg:col-span-3">
        <h2 className="text-sm font-semibold text-white">E-mails</h2>
        <ul className="mt-4 space-y-4">{contactChannels.map(channel => <li key={channel.email}><span className="block text-sm text-on-dark">{channel.title}</span><a className="inline-flex min-h-8 items-center break-all text-[0.9375rem] text-white underline decoration-white/30 underline-offset-4 hover:decoration-brand" href={`mailto:${channel.email}`}>{channel.email}</a></li>)}</ul>
      </div>
      <div className="lg:col-span-3">
        <h2 className="text-sm font-semibold text-white">Escritório</h2>
        <address className="mt-4 text-[0.9375rem] not-italic leading-7 text-on-dark">{site.address}</address>
        <a href={site.mapsUrl} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex min-h-10 items-center text-[0.9375rem] font-semibold text-white underline decoration-brand decoration-2 underline-offset-[6px] hover:decoration-4">Ver no mapa<span className="sr-only"> (abre em nova aba)</span></a>
      </div>
    </div>
    <div className="border-t border-white/10">
      <div className="wrap flex flex-col gap-2 py-6 text-sm text-on-dark sm:flex-row sm:items-center sm:justify-between">
        <span>© {new Date().getFullYear()} {site.name} · CNPJ {site.cnpj}</span>
        <Link href="/privacidade" className="inline-flex min-h-10 items-center hover:text-white">Política de privacidade</Link>
      </div>
    </div>
  </footer>;
}
