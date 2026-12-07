"use client";

import { useId, useRef, useState, type ChangeEvent, type ComponentProps, type FormEvent } from "react";
import Link from "next/link";
import { Building2, ClipboardCheck, FileText, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

const multiQuotes = [
  "Não", "Agger/Aggilizador", "Quiver", "TEX/Teleport", "Segfy",
  "Segurolink", "Corretagem Fácil", "Infocap",
];

const segments = [
  "Automóvel Individual", "Residencial", "Empresarial (abaixo de R$30MM de IS)",
  "Empresarial (acima de R$30MM de IS)", "RD Máquinas e Equipamentos",
  "Garantia", "Automóvel Frota",
];

const insurers = [
  "Bradesco", "Darwin", "Excelsior", "Ezze", "Justos", "Mapfre", "Pottencial",
  "Sompo", "Suhai", "Youse", "Zurich", "MetLife", "AXA",
];

const documents = [
  { name: "comprovante-endereco", label: "Comprovante de Endereço" },
  { name: "contrato-social", label: "Contrato Social", hint: "Selecione a última atualização." },
  { name: "cartao-cnpj", label: "Cartão CNPJ" },
  {
    name: "dados-bancarios",
    label: "Comprovante de Dados Bancários",
    hint: "O comprovante deve mostrar agência, conta, razão social e CNPJ da corretora. Pode ser um extrato, cheque, captura do internet banking ou foto do cartão com os dados do cartão ocultos, em PDF.",
  },
  {
    name: "inscricao-municipal",
    label: "Inscrição Municipal",
    hint: "Use um documento dentro da validade ou emitido nos últimos 180 dias.",
  },
  { name: "responsavel-socios", label: "Documento do Responsável Técnico e Sócios", multiple: true },
  { name: "documentos-adicionais", label: "Documentos e declarações adicionais", optional: true, multiple: true },
];

const panelClass = "min-w-0 border border-[#e5e7e9] bg-white p-5 sm:p-8";
const hintClass = "mt-1 text-sm leading-6 text-[#5e6874]";
const checkboxClass = "mt-0.5 size-5 shrink-0 accent-[#242932] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#9a721d]";

function TextField({ label, name, hint, wrapperClassName = "", ...props }: ComponentProps<typeof Input> & {
  label: string;
  name: string;
  hint?: string;
  wrapperClassName?: string;
}) {
  return (
    <div className={`min-w-0 space-y-2 ${wrapperClassName}`}>
      <Label htmlFor={name}>{label} *</Label>
      {hint && <p id={name + "-hint"} className={hintClass}>{hint}</p>}
      <Input id={name} name={name} required aria-describedby={hint ? name + "-hint" : undefined} {...props} />
    </div>
  );
}

function ChoiceGroup({ name, label, options, allowOther = false }: {
  name: string;
  label: string;
  options: string[];
  allowOther?: boolean;
}) {
  const [other, setOther] = useState(false);
  const firstChoice = useRef<HTMLInputElement>(null);
  const hintId = useId();

  return (
    <fieldset data-required-choices className="min-w-0 space-y-3 border-0" aria-describedby={hintId}
      onChange={() => firstChoice.current?.setCustomValidity("")}>
      <legend className="text-sm font-semibold">{label} *</legend>
      <p id={hintId} className={hintClass}>Selecione pelo menos uma opção.</p>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {options.map((option, index) => (
          <label key={option} className="flex cursor-pointer items-start gap-3 border border-[#e5e7e9] bg-[#f8f8f9] p-3 text-sm leading-5">
            <input type="checkbox" className={checkboxClass} name={name} value={option}
              ref={index === 0 ? firstChoice : undefined} />
            {option}
          </label>
        ))}
        {allowOther && (
          <label className="flex cursor-pointer items-start gap-3 border border-[#e5e7e9] bg-[#f8f8f9] p-3 text-sm leading-5">
            <input type="checkbox" className={checkboxClass} name={name} value="Outro"
              checked={other} onChange={event => setOther(event.target.checked)} />
            Outro
          </label>
        )}
      </div>
      {other && <TextField label="Especifique a outra opção" name={name + "-outro"} />}
    </fieldset>
  );
}

function PdfField({ name, label, hint, optional, multiple }: (typeof documents)[number]) {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<string[]>([]);
  const [error, setError] = useState("");

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const field = event.currentTarget;
    const selection = field.files;
    const selectedFiles = Array.from(selection ?? []);
    setFiles(selectedFiles.map(file => file.name));
    setError("");
    field.setCustomValidity(selectedFiles.length ? "Aguarde a verificação dos PDFs." : "");

    const checks = await Promise.all(selectedFiles.map(async file => {
      if (!/\.pdf$/i.test(file.name)) return false;
      try {
        const header = await file.slice(0, 5).text();
        return header === "%PDF-";
      } catch {
        return false;
      }
    }));
    if (field.files !== selection) return;

    const message = checks.every(Boolean) ? "" : "Selecione apenas arquivos PDF válidos.";
    field.setCustomValidity(message);
    setError(message);
  }

  function clearFiles() {
    if (input.current) {
      input.current.value = "";
      input.current.setCustomValidity("");
      input.current.dispatchEvent(new Event("input", { bubbles: true }));
      input.current.focus();
    }
    setFiles([]);
    setError("");
  }

  return (
    <div className="min-w-0 space-y-2 border border-[#e5e7e9] bg-[#f8f8f9] p-4">
      <Label htmlFor={name}>{label}{optional ? " (opcional)" : " *"}</Label>
      {hint && <p id={name + "-hint"} className={hintClass}>{hint}</p>}
      <Input
        ref={input}
        id={name}
        name={name}
        type="file"
        accept=".pdf,application/pdf"
        multiple={multiple}
        required={!optional}
        aria-invalid={error ? true : undefined}
        aria-describedby={[hint && name + "-hint", error && name + "-error"].filter(Boolean).join(" ") || undefined}
        onChange={handleFiles}
        className="h-auto min-h-12 cursor-pointer truncate px-2 py-2 file:mr-2 file:cursor-pointer file:rounded-sm file:border-0 file:bg-[#f2e7c9] file:px-2 file:py-1.5 file:text-sm file:font-semibold file:text-[#242932]"
      />
      {files.length > 1 && (
        <ul aria-label="Arquivos selecionados" className="list-disc space-y-1 pl-5 text-sm text-[#5e6874]">
          {files.map((file, index) => <li key={index} className="break-all">{file}</li>)}
        </ul>
      )}
      {error && <p id={name + "-error"} role="alert" className="text-sm text-red-800">{error}</p>}
      {files.length > 0 && (
        <Button type="button" variant="ghost" size="sm" onClick={clearFiles}>
          Limpar seleção
        </Button>
      )}
    </div>
  );
}

export function PartnerForm() {
  const [simpleTax, setSimpleTax] = useState(false);
  const [validated, setValidated] = useState(false);

  function validateForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    for (const group of form.querySelectorAll("[data-required-choices]")) {
      if (!group.querySelector("input:checked")) {
        const firstChoice = group.querySelector<HTMLInputElement>("input[type=checkbox]");
        firstChoice?.setCustomValidity("Selecione pelo menos uma opção.");
        firstChoice?.reportValidity();
        return;
      }
    }
    setValidated(true);
  }

  return (
    // A prévia não deve enviar dados, mesmo antes de o JavaScript carregar.
    <form method="dialog" onSubmit={validateForm} onInput={() => setValidated(false)} className="space-y-6">
      <div className="border-l-2 border-[#D8AF45] bg-[#fbf7eb] px-5 py-4 text-sm leading-6 text-[#5b4a22]">
        <p><strong>Prévia do cadastro.</strong> O preenchimento e a seleção dos PDFs acontecem apenas nesta página. Os dados e arquivos não são enviados nem salvos.</p>
        <p className="mt-1">Campos marcados com * são obrigatórios.</p>
      </div>

      <section aria-labelledby="broker-details" className={panelClass}>
        <h2 id="broker-details" className="mb-6 flex items-center gap-3 text-xl font-semibold sm:text-2xl">
          <Building2 aria-hidden="true" className="size-5 shrink-0 text-[#9a721d]" />
          Dados da corretora
        </h2>
        <div className="grid gap-5 sm:grid-cols-2">
          <TextField name="razao-social" label="Razão Social" autoComplete="organization" wrapperClassName="sm:col-span-2" />
          <TextField name="cnpj" label="CNPJ" />
          <TextField name="susep" label="SUSEP da Corretora" />
          <TextField name="telefone" label="Telefone da Corretora" type="tel" autoComplete="tel" />
          <TextField name="email" label="E-mail da Corretora" type="email" autoComplete="email" />
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="endereco">Endereço Completo *</Label>
            <Textarea id="endereco" name="endereco" autoComplete="street-address" required />
          </div>
        </div>
      </section>

      <section aria-labelledby="broker-profile" className={panelClass}>
        <h2 id="broker-profile" className="mb-6 flex items-center gap-3 text-xl font-semibold sm:text-2xl">
          <ClipboardCheck aria-hidden="true" className="size-5 shrink-0 text-[#9a721d]" />
          Perfil e seguradoras
        </h2>
        <div className="space-y-6">
          <ChoiceGroup name="multicalculo" label="A corretora utiliza multicálculo? Se sim, qual?" options={multiQuotes} allowOther />
          <ChoiceGroup name="foco" label="Qual o foco da corretora?" options={segments} allowOther />
          <TextField name="producao" label="Produção da corretora no último ano" inputMode="decimal"
            placeholder="Ex.: R$ 100.000,00"
            hint="Informe o valor aproximado de prêmio emitido no último ano. Esse dado ajuda a liberar o cadastro nas seguradoras." />
          <ChoiceGroup name="seguradoras" label="Em quais seguradoras deseja se cadastrar?" options={insurers} />
          <fieldset className="space-y-3 border-0">
            <legend className="text-sm font-semibold">Optante pelo Simples? Se sim, informe a alíquota. *</legend>
            <div className="flex flex-wrap gap-5">
              {["Sim", "Não"].map(option => (
                <label key={option} className="flex cursor-pointer items-center gap-2 text-sm">
                  <input className={checkboxClass} type="radio" name="simples" value={option} required
                    onChange={() => setSimpleTax(option === "Sim")} />
                  {option}
                </label>
              ))}
            </div>
            {simpleTax && <TextField name="aliquota-iss" label="Alíquota de ISS (%)" type="number"
              min={2} max={5} step="any" inputMode="decimal" hint="Informe a alíquota entre 2% e 5%." />}
          </fieldset>
        </div>
      </section>

      <section aria-labelledby="broker-documents" className={panelClass}>
        <h2 id="broker-documents" className="flex items-center gap-3 text-xl font-semibold sm:text-2xl">
          <FileText aria-hidden="true" className="size-5 shrink-0 text-[#9a721d]" />
          Documentos da corretora
        </h2>
        <p className={hintClass}>Selecione os documentos em formato PDF.</p>
        <div className="mt-6 grid gap-4 sm:grid-cols-2">
          {documents.map(document => <PdfField key={document.name} {...document} />)}
        </div>
      </section>

      <section aria-labelledby="broker-consent" className={panelClass}>
        <h2 id="broker-consent" className="flex items-center gap-3 text-xl font-semibold sm:text-2xl">
          <ShieldCheck aria-hidden="true" className="size-5 shrink-0 text-[#9a721d]" />
          Informativo sobre a LGPD e termo de consentimento
        </h2>
        <div id="partner-privacy-note" className="mt-4 space-y-3 text-sm leading-6 text-[#5e6874]">
          <p>Os dados e documentos do cadastro destinam-se exclusivamente ao credenciamento profissional junto às seguradoras parceiras da Schmid Assessoria. O tratamento deve preservar a segurança e o sigilo das informações, conforme a LGPD (Lei nº 13.709/2018).</p>
          <p>O consentimento pode ser revogado a qualquer momento mediante solicitação. Consulte a <Link href="/privacidade" className="font-semibold text-[#775816] underline underline-offset-4">política de privacidade</Link>.</p>
        </div>
        <label className="mt-5 flex cursor-pointer items-start gap-3 text-sm font-medium leading-6">
          <input type="checkbox" name="consentimento" className={checkboxClass} aria-describedby="partner-privacy-note" required />
          Li e autorizo o uso e o compartilhamento dos meus dados pessoais e profissionais com as seguradoras parceiras para fins de cadastro e credenciamento. *
        </label>
      </section>

      <Button type="submit" size="lg" className="w-full sm:w-auto">Validar preenchimento</Button>
      {validated && <p role="status" className="border-l-2 border-[#D8AF45] bg-[#fbf7eb] px-5 py-4 text-sm text-[#5b4a22]">
        Preenchimento validado nesta página. Nenhum dado ou documento foi enviado.
      </p>}
    </form>
  );
}
