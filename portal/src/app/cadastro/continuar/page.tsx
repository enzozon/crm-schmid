import type { Metadata } from "next";
import { CadastroForm } from "@/components/forms/cadastro-form";

export const metadata: Metadata = {
  title: "Continuar cadastro",
  description: "Retome o cadastro de corretora parceira de onde parou.",
  robots: { index: false, follow: false },
  // o token fica no fragmento; mesmo assim, nenhum Referer sai desta página
  referrer: "no-referrer",
};

/** Link "continuar cadastro" (spec 020, regra 5): abre o assistente na etapa seguinte à última salva. */
export default function ContinuarCadastroPage() {
  return (
    <>
      <section className="border-b border-linha bg-superficie">
        <div className="wrap py-10 sm:py-14">
          <div className="mx-auto max-w-3xl">
            <h1 className="t-h1 text-tinta">Continuar cadastro</h1>
            <p className="t-lead mt-4 max-w-[58ch]">
              Os dados que você já informou estão preenchidos. Confira e siga de onde parou.
            </p>
          </div>
        </div>
      </section>
      <section aria-label="Formulário de cadastro" className="py-10 sm:py-14 lg:py-16">
        <div className="wrap">
          <CadastroForm continuar />
        </div>
      </section>
    </>
  );
}
