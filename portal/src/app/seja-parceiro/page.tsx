import type { Metadata } from "next";
import { PageHero } from "@/components/content/page-hero";
import { PartnerForm } from "@/components/forms/partner-form";

export const metadata: Metadata = {
  title: "Seja uma corretora parceira",
  description: "Preencha o cadastro de parceria da Schmid Assessoria de Seguros.",
};

export default function SejaParceiroPage() {
  return (
    <>
      <PageHero
        eyebrow="Cadastro de corretores"
        title="Seja uma corretora parceira"
        description="Preencha os dados da sua corretora, selecione as seguradoras de interesse e reúna os documentos em PDF."
      />
      <section aria-label="Formulário de cadastro" className="bg-[#F1F2F4] py-12 sm:py-16">
        <div className="container-shell max-w-5xl">
          <PartnerForm />
        </div>
      </section>
    </>
  );
}
