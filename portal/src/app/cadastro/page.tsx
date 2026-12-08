import type { Metadata } from "next";
import { CadastroForm } from "@/components/forms/cadastro-form";

export const metadata: Metadata = {
  title: "Cadastro de corretora parceira",
  description: "Cadastre a sua corretora na Schmid Assessoria de Seguros e escolha as seguradoras de interesse.",
  robots: { index: false, follow: true },
  alternates: { canonical: "/cadastro" },
};

export default function CadastroPage() {
  return (
    <>
      <section className="border-b border-linha bg-superficie">
        <div className="wrap py-10 sm:py-14">
          <div className="mx-auto max-w-3xl">
            <h1 className="t-h1 text-tinta">Cadastro de corretora parceira</h1>
            <p className="t-lead mt-4 max-w-[58ch]">
              Informe o CNPJ, escolha as seguradoras e complete os dados pedidos por elas. O cadastro chega direto à equipe da Schmid.
            </p>
          </div>
        </div>
      </section>
      <section aria-label="Formulário de cadastro" className="py-10 sm:py-14 lg:py-16">
        <div className="wrap">
          <CadastroForm />
        </div>
      </section>
    </>
  );
}
