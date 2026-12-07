import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return <section className="wrap flex min-h-[60vh] flex-col items-start justify-center py-20">
    <h1 className="t-h1">Página não encontrada</h1>
    <p className="t-lead mt-4 max-w-lg">O endereço pode ter mudado ou sido digitado errado.</p>
    <div className="mt-8 flex flex-wrap gap-3"><Button asChild variant="dark"><Link href="/">Voltar ao início</Link></Button><Button asChild variant="outline"><Link href="/seguradoras">Ver seguradoras</Link></Button></div>
  </section>;
}
