import Link from "next/link";
import { ArrowUpRight, MapPin } from "lucide-react";
import { Brand } from "@/components/layout/brand";
import { contactChannels, navigation, site } from "@/data/site";

export function Footer() {
  return <footer className="bg-[#242932] text-white">
    <div className="container-shell grid gap-12 py-16 md:grid-cols-2 lg:grid-cols-[1.3fr_0.8fr_1.2fr_1.1fr] lg:gap-10 lg:py-20">
      <div><Brand light /><p className="mt-7 max-w-xs text-sm leading-7 text-[#aeb5bf]">Soluções em seguros e suporte especializado para clientes e corretores parceiros.</p><p className="mt-5 text-xs font-semibold uppercase tracking-[0.18em] text-[#D8AF45]">Vitória · Espírito Santo</p></div>
      <div><h2 className="footer-title">Navegação</h2><ul className="mt-6 space-y-3">{navigation.map(item => <li key={item.href}><Link href={item.href} className="footer-link">{item.label}</Link></li>)}</ul></div>
      <div><h2 className="footer-title">Canais de atendimento</h2><ul className="mt-6 space-y-4">{contactChannels.map(channel => <li key={channel.email}><span className="block text-xs text-[#9fa8b4]">{channel.title}</span><a className="footer-link break-all" href={`mailto:${channel.email}`}>{channel.email}</a></li>)}</ul></div>
      <div><h2 className="footer-title">Onde estamos</h2><p className="mt-6 flex items-start gap-2 text-sm leading-6 text-[#aeb5bf]"><MapPin className="mt-1 size-4 shrink-0 text-[#D8AF45]" />{site.address}</p><a href={site.mapsUrl} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-[#D8AF45] hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]">Ver no mapa <ArrowUpRight className="size-4" /></a></div>
    </div>
    <div className="border-t border-white/10"><div className="container-shell flex flex-col gap-3 py-6 text-xs text-[#909aa6] sm:flex-row sm:items-center sm:justify-between"><span>© {new Date().getFullYear()} Schmid Assessoria de Seguros. Todos os direitos reservados.</span><Link href="/privacidade" className="w-fit hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]">Política de privacidade</Link></div></div>
  </footer>;
}
