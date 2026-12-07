import type { ReactNode } from "react";

export function PageHero({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children?: ReactNode }) {
  return <section className="relative overflow-hidden bg-[#242932] py-20 text-white sm:py-24 lg:py-28"><div aria-hidden="true" className="hero-grid absolute inset-y-0 right-0 w-1/2 opacity-60" /><div aria-hidden="true" className="absolute -right-20 -top-24 size-[450px] rounded-full border border-[#D8AF45]/15" /><div className="container-shell relative"><div className="max-w-3xl"><p className="eyebrow">{eyebrow}</p><h1 className="mt-6 text-4xl font-semibold leading-[1.12] tracking-[-0.05em] sm:text-5xl lg:text-6xl">{title}</h1><p className="mt-6 max-w-2xl text-base leading-8 text-[#c0c7d0] sm:text-lg">{description}</p>{children && <div className="mt-9">{children}</div>}</div></div></section>;
}
