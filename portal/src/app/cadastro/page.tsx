import type { Metadata } from "next";
import { CadastroForm } from "@/components/forms/cadastro-form";

export const metadata: Metadata = {
  title: "Cadastro de corretora parceira",
  description: "Cadastre a sua corretora na Schmid Assessoria de Seguros e escolha as seguradoras de interesse.",
  robots: { index: false, follow: true },
  alternates: { canonical: "/cadastro" },
};

export default function CadastroPage() {
  return <>
    <section className="border-b border-line bg-mist">
      <div className="wrap grid gap-8 py-10 sm:py-14 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-7">
          <h1 className="t-h1">Cadastro de corretora parceira</h1>
          <p className="t-lead mt-4 max-w-[54ch]">Informe o CNPJ, escolha as seguradoras e complete os dados pedidos por elas. O cadastro chega direto à equipe da Schmid.</p>
        </div>
      </div>
    </section>
    <section aria-label="Formulário de cadastro" className="py-10 sm:py-14 lg:py-20">
      <div className="wrap"><CadastroForm /></div>
    </section>
  </>;
}
