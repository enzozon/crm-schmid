import Image from "next/image";
import Link from "next/link";
import { cn } from "@/lib/utils";

export function Brand({ light = false, className }: { light?: boolean; className?: string }) {
  return <Link href="/" aria-label="Schmid Assessoria de Seguros, página inicial" className={cn("inline-flex min-h-11 items-center gap-2 sm:gap-2.5", className)}>
    <span className={cn("grid size-9 shrink-0 place-items-center rounded-xs sm:size-10", light ? "bg-white/5 ring-1 ring-white/10" : "bg-[#0A0E17] ring-1 ring-linha")}>
      <Image src="/monograma-96.webp" width={96} height={96} alt="" className="size-7 sm:size-8" priority />
    </span>
    <span className={cn("flex flex-col leading-none", light ? "text-white" : "text-tinta")}>
      <span className="font-display text-base font-bold tracking-[0.06em] sm:text-lg">SCHMID</span>{" "}
      <span className={cn("mt-1 text-[0.625rem] font-semibold tracking-[0.03em] sm:text-[0.6875rem] sm:tracking-[0.04em]", light ? "text-on-dark" : "text-tinta-suave")}>Assessoria de Seguros</span>
    </span>
  </Link>;
}
