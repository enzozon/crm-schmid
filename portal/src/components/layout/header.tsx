"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { navigation, primaryCta } from "@/data/site";
import { Brand } from "@/components/layout/brand";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { CtaLabel } from "@/components/content/cta-label";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const links = [...navigation.slice(0, 2), { label: "Guias", short: "Guias", href: "/corretores#guias" }, ...navigation.slice(2)];

export function Header() {
  const pathname = usePathname();
  const navLink = (item: (typeof links)[number], compact = false) => {
    const current = pathname === item.href;
    return <Link key={item.href} href={item.href} aria-current={current ? "page" : undefined}
      className={cn(compact ? "px-1.5 text-sm" : "px-3 text-[0.9375rem]", "relative inline-flex min-h-11 shrink-0 items-center font-medium text-tinta-2 transition-colors hover:text-tinta",
        compact ? "after:inset-x-1.5" : "after:inset-x-3", "after:absolute after:bottom-1.5 after:h-0.5 after:origin-left after:scale-x-0 after:bg-acao after:transition-transform after:duration-200 after:ease-out hover:after:scale-x-100",
        current && "text-tinta after:scale-x-100 after:bg-tinta")}>{compact ? item.short : item.label}</Link>;
  };

  return <header className="sticky top-0 z-50 border-b border-linha bg-fundo/95 backdrop-blur supports-[backdrop-filter]:bg-fundo/85">
    <div className="wrap flex min-h-16 items-center gap-2 sm:gap-4 lg:min-h-20">
      <Brand className="shrink-0" />
      <nav aria-label="Navegação principal" className="ml-auto hidden lg:flex">{links.map(item => navLink(item))}</nav>
      <div className="ml-auto flex min-w-0 items-center gap-1.5 sm:shrink-0 sm:gap-2 lg:ml-2">
        <ThemeToggle />
        <Button asChild size="sm" className="min-w-0 px-2.5 py-2 text-center text-xs leading-tight sm:px-4 sm:text-sm"><Link href={primaryCta.href}><CtaLabel label={primaryCta.label} shortLabel={primaryCta.shortLabel} /></Link></Button>
      </div>
    </div>
    <nav aria-label="Navegação principal no celular" className="border-t border-linha lg:hidden">
      <div className="wrap flex justify-between overflow-x-auto [scrollbar-width:none]">{links.map(item => navLink(item, true))}</div>
    </nav>
  </header>;
}
