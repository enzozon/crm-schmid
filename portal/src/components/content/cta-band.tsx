import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";

// Fechamento de página: faixa inteira no amarelo da marca.
export function CtaBand({ title, description, href, label, secondary }: { title: string; description: string; href: string; label: string; secondary?: { href: string; label: string } }) {
  return <section aria-labelledby="cta-final" className="bg-brand text-ink">
    <div className="wrap grid gap-8 py-16 lg:grid-cols-12 lg:items-end lg:py-24">
      <div className="lg:col-span-8">
        <h2 id="cta-final" className="t-h2 max-w-[20ch]">{title}</h2>
        <p className="mt-4 max-w-[56ch] text-lg leading-8 text-ink">{description}</p>
      </div>
      <div className="flex flex-col gap-3 lg:col-span-4 lg:items-end">
        <Button asChild variant="dark" size="lg" className="w-full sm:w-fit"><Link href={href}>{label}<ArrowRight aria-hidden="true" className="size-5" /></Link></Button>
        {secondary && <Link href={secondary.href} className="inline-flex min-h-11 items-center font-semibold underline decoration-ink/40 decoration-2 underline-offset-[6px] hover:decoration-ink">{secondary.label}</Link>}
      </div>
    </div>
  </section>;
}
