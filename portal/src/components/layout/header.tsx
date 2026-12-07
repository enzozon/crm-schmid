"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import { navigation } from "@/data/site";
import { Brand } from "@/components/layout/brand";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const knowledgeLinks = [
  { label: "Como solicitar uma cotação", href: "/corretores#guia-cotacao" },
  { label: "Seguradoras e ramos", href: "/corretores#guia-seguradoras" },
  { label: "Como iniciar uma parceria", href: "/corretores#guia-parceria" },
] as const;

export function Header() {
  const pathname = usePathname();

  const navLink = (item: (typeof navigation)[number]) => (
    <Link
      key={item.href}
      href={item.href}
      aria-current={pathname === item.href ? "page" : undefined}
      className={cn(
        "flex min-h-12 items-center justify-center border-b-2 border-transparent px-1 text-center text-xs font-semibold leading-tight text-[#59616d] transition-colors hover:text-[#242932] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#D8AF45] sm:text-sm",
        pathname === item.href && "border-[#D8AF45] text-[#242932]",
      )}
    >
      {item.label}
    </Link>
  );

  return (
    <header className="sticky top-0 z-50 border-b border-[#e6e8eb] bg-white/95 backdrop-blur-md">
      <div className="container-shell flex min-h-16 items-center justify-between gap-4 py-2 sm:min-h-20">
        <Brand />
        <Button asChild variant="dark" size="sm" className="hidden sm:inline-flex">
          <Link href="/contato">Fale conosco <ArrowUpRight className="size-4" /></Link>
        </Button>
      </div>
      <nav aria-label="Navegação principal" className="container-shell grid grid-cols-3 border-t border-[#edf0f2] lg:grid-cols-6">
        {navigation.slice(0, 3).map(navLink)}
        <details className="group static">
          <summary
            className={cn(
              "flex min-h-12 cursor-pointer list-none items-center justify-center gap-1 border-b-2 border-transparent px-1 text-center text-xs font-semibold leading-tight text-[#59616d] transition-colors hover:text-[#242932] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#D8AF45] sm:text-sm [&::-webkit-details-marker]:hidden",
              pathname === "/corretores" && "border-[#D8AF45] text-[#242932]",
            )}
          >
            Conhecimento <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 transition-transform group-open:rotate-180" />
          </summary>
          <div className="absolute inset-x-0 top-full z-50 max-h-[min(70vh,30rem)] overflow-y-auto border-y border-[#e6e8eb] bg-white shadow-xl">
            <div className="container-shell grid gap-8 py-6 md:grid-cols-[1.3fr_1fr] md:py-8">
              <div>
                <p className="text-xs font-bold uppercase tracking-[0.18em] text-[#a47a20]">Guias para corretores</p>
                <div className="mt-4 grid gap-1">
                  {knowledgeLinks.map((item) => (
                    <a key={item.href} href={item.href} className="rounded-sm px-3 py-3 text-sm font-medium text-[#242932] hover:bg-[#f5f3ed] focus-visible:outline-2 focus-visible:outline-[#D8AF45]">
                      {item.label}
                    </a>
                  ))}
                </div>
              </div>
              <div className="border-t border-[#e6e8eb] pt-6 md:border-l md:border-t-0 md:pl-8 md:pt-0">
                <p className="text-xs font-bold uppercase tracking-[0.18em] text-[#a47a20]">Acesso rápido</p>
                <div className="mt-4 grid gap-1">
                  <a href="/corretores#conhecimento" className="rounded-sm px-3 py-3 text-sm font-medium text-[#242932] hover:bg-[#f5f3ed]">Ver todos os guias</a>
                  <a href="/seguradoras" className="rounded-sm px-3 py-3 text-sm font-medium text-[#242932] hover:bg-[#f5f3ed]">Consultar seguradoras</a>
                  <a href="/contato?perfil=parceira" className="rounded-sm px-3 py-3 text-sm font-medium text-[#242932] hover:bg-[#f5f3ed]">Falar com a Schmid</a>
                </div>
              </div>
            </div>
          </div>
        </details>
        {navigation.slice(3).map(navLink)}
      </nav>
    </header>
  );
}
