import type { ReactNode } from "react";

// Abertura das páginas internas: fundo claro, um H1, uma frase de apoio e as ações.
export function PageHero({ title, description, children, aside }: { title: string; description: string; children?: ReactNode; aside?: ReactNode }) {
  return <section className="border-b border-line bg-mist">
    <div className="wrap grid gap-10 py-14 sm:py-20 lg:grid-cols-12 lg:items-end lg:py-24">
      <div className="lg:col-span-7">
        <h1 className="t-h1 max-w-[18ch]">{title}</h1>
        <p className="t-lead mt-5 max-w-[58ch]">{description}</p>
        {children && <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:flex-wrap">{children}</div>}
      </div>
      {aside && <div className="lg:col-span-4 lg:col-start-9">{aside}</div>}
    </div>
  </section>;
}
