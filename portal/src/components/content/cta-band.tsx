import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";

export function CtaBand({ eyebrow = "Vamos conversar", title = "A próxima conversa pode fazer a diferença.", description = "Conte com a Schmid para entender suas necessidades e encontrar o canal de atendimento adequado.", href = "/contato", label = "Entrar em contato" }: { eyebrow?: string; title?: string; description?: string; href?: string; label?: string }) {
  return <section className="bg-[#242932] py-16 text-white lg:py-20"><div className="container-shell flex flex-col gap-8 lg:flex-row lg:items-center lg:justify-between"><div className="max-w-2xl"><p className="eyebrow">{eyebrow}</p><h2 className="mt-4 text-3xl font-semibold leading-tight tracking-[-0.04em] sm:text-4xl">{title}</h2><p className="mt-4 max-w-xl text-sm leading-7 text-[#b6bec8]">{description}</p></div><Button asChild size="lg" className="w-fit shrink-0"><Link href={href}>{label}<ArrowUpRight className="size-5" /></Link></Button></div></section>;
}
