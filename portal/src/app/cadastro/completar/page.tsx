import type { Metadata } from "next";
import { CompletarForm } from "@/components/forms/completar-form";

export const metadata: Metadata = {
  title: "Completar cadastro",
  description: "Adicione seguradoras a um cadastro de corretora já enviado.",
  robots: { index: false, follow: false },
  // o token fica no fragmento; mesmo assim, nenhum Referer sai desta página
  referrer: "no-referrer",
};

export default function CompletarPage() {
  return <>
    <section className="border-b border-line bg-mist">
      <div className="wrap py-10 sm:py-14">
        <h1 className="t-h1">Completar cadastro</h1>
        <p className="t-lead mt-4 max-w-[54ch]">Adicione outras seguradoras ao cadastro que você já enviou.</p>
      </div>
    </section>
    <section aria-label="Formulário para completar o cadastro" className="py-10 sm:py-14">
      <div className="wrap"><CompletarForm /></div>
    </section>
  </>;
}
