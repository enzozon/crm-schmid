import Image from "next/image";
import Link from "next/link";
import { cn } from "@/lib/utils";

export function Brand({ light = false, className }: { light?: boolean; className?: string }) {
  return <Link href="/" aria-label="Schmid Assessoria de Seguros, página inicial" className={cn("inline-flex min-h-11 items-center gap-2.5", className)}>
    <span className={cn("grid size-10 shrink-0 place-items-center rounded-xs", light ? "bg-white/5" : "bg-ink")}>
      <Image src="/monograma-96.webp" width={96} height={96} alt="" className="size-8" priority />
    </span>
    <span className={cn("flex flex-col leading-none", light ? "text-white" : "text-ink")}>
      <span className="font-display text-lg font-bold tracking-[0.08em] [font-stretch:92%]">SCHMID</span>
      <span className={cn("mt-1 text-[0.6875rem] font-semibold tracking-[0.04em]", light ? "text-on-dark" : "text-muted")}>Assessoria de Seguros</span>
    </span>
  </Link>;
}
