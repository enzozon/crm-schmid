import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return <section className="container-shell flex min-h-[60vh] flex-col items-start justify-center py-20"><p className="eyebrow">Erro 404</p><h1 className="mt-4 text-4xl font-semibold tracking-[-.05em]">Página não encontrada.</h1><p className="mt-4 max-w-lg text-base leading-8 text-[#65707d]">O endereço pode ter mudado ou sido digitado incorretamente.</p><Button asChild variant="dark" className="mt-8"><Link href="/"><ArrowLeft className="size-4" /> Voltar ao início</Link></Button></section>;
}
