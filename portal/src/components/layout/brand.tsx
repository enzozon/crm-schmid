import Image from "next/image";
import Link from "next/link";
import { site } from "@/data/site";
import { cn } from "@/lib/utils";

export function Brand({ light = false, className }: { light?: boolean; className?: string }) {
  return <Link href="/" aria-label="Schmid Assessoria de Seguros — início" className={cn("inline-flex items-center gap-3 outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]", className)}>
    <Image
      {...site.logo}
      alt=""
      sizes="44px"
      className={cn("size-11 shrink-0 object-contain", !light && "drop-shadow-[0_1px_1px_rgba(36,41,50,0.8)]")}
    />
    <span className={cn("flex flex-col leading-none", light ? "text-white" : "text-[#242932]")}><span className="text-xl font-extrabold tracking-[0.02em]">SCHMID</span><span className="mt-1 text-[9px] font-bold uppercase tracking-[0.22em] text-[#D8AF45]">Assessoria de Seguros</span></span>
  </Link>;
}
