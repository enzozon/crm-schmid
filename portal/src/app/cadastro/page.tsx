import type { Metadata } from "next";
import { PartnerForm } from "@/components/forms/partner-form";
import { requiredDocuments } from "@/data/partnership";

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
          <p className="t-lead mt-4 max-w-[54ch]">Quatro etapas: dados da corretora, perfil e seguradoras, documentos em PDF e consentimento.</p>
          <p className="mt-5 max-w-[60ch] rounded-xs border border-brand bg-white px-4 py-3 text-[0.9375rem] leading-6 text-ink-2">
            <strong className="text-ink">Prévia do cadastro.</strong> O preenchimento e a seleção dos PDFs acontecem só nesta página. Os dados e arquivos não são enviados nem salvos.
          </p>
        </div>
        <div className="lg:col-span-4 lg:col-start-9">
          <h2 className="text-[0.9375rem] font-semibold text-ink">Tenha em mãos, em PDF</h2>
          <ul className="mt-3 space-y-2 text-[0.9375rem] leading-6 text-ink-2">
            {requiredDocuments.map(doc => <li key={doc} className="flex gap-2"><span aria-hidden="true" className="mt-2.5 size-1.5 shrink-0 bg-brand-ink" />{doc}</li>)}
          </ul>
        </div>
      </div>
    </section>
    <section aria-label="Formulário de cadastro" className="py-10 sm:py-14 lg:py-20">
      <div className="wrap"><PartnerForm /></div>
    </section>
  </>;
}
