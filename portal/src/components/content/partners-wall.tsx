import Image from "next/image";
import { featuredPartners } from "@/data/partners";
import { cn } from "@/lib/utils";

// Prova real: as 14 marcas cadastradas, em grade fixa (sem carrossel).
export function PartnersWall({ className }: { className?: string }) {
  return <ul className={cn("grid grid-cols-2 border-l border-t border-line sm:grid-cols-4 lg:grid-cols-7", className)}>
    {featuredPartners.map(partner => <li key={partner.name} className="flex h-24 items-center justify-center border-b border-r border-line bg-white px-4 sm:h-28">
      <Image src={partner.logo} alt={partner.name} width={160} height={80} loading="lazy" className="h-12 w-auto max-w-[8.5rem] object-contain sm:h-14" />
    </li>)}
  </ul>;
}
