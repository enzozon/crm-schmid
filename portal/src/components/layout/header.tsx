"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { navigation, primaryCta } from "@/data/site";
import { Brand } from "@/components/layout/brand";
import { CtaLabel } from "@/components/content/cta-label";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const links = [...navigation.slice(0, 2), { label: "Guias", short: "Guias", href: "/corretores#guias" }, ...navigation.slice(2)];

export function Header() {
  const pathname = usePathname();
  const navLink = (item: (typeof links)[number], compact = false) => {
    const current = pathname === item.href;
    return <Link key={item.href} href={item.href} aria-current={current ? "page" : undefined}
      className={cn(compact ? "px-1.5 text-sm" : "px-3 text-[0.9375rem]", "relative inline-flex min-h-11 shrink-0 items-center font-medium text-ink-2 transition-colors hover:text-ink",
        compact ? "after:inset-x-1.5" : "after:inset-x-3", "after:absolute after:bottom-1.5 after:h-0.5 after:origin-left after:scale-x-0 after:bg-brand after:transition-transform after:duration-300 hover:after:scale-x-100",
        current && "text-ink after:scale-x-100 after:bg-ink")}>{compact ? item.short : item.label}</Link>;
  };

  return <header className="sticky top-0 z-50 border-b border-line bg-white/95 backdrop-blur supports-[backdrop-filter]:bg-white/85">
    <div className="wrap flex min-h-16 items-center gap-4 lg:min-h-20">
      <Brand />
      <nav aria-label="Navegação principal" className="ml-auto hidden lg:flex">{links.map(item => navLink(item))}</nav>
      <Button asChild size="sm" className="ml-auto py-2 text-center leading-tight lg:ml-2"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /></Link></Button>
    </div>
    <nav aria-label="Navegação principal no celular" className="border-t border-line lg:hidden">
      <div className="wrap flex justify-between overflow-x-auto [scrollbar-width:none]">{links.map(item => navLink(item, true))}</div>
    </nav>
  </header>;
}
