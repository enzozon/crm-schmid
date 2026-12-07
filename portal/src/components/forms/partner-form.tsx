"use client";

import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ChangeEvent, type ComponentProps, type FormEvent } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { cadastroInsurers } from "@/data/partnership";
import { cn } from "@/lib/utils";

const multiQuotes = [
  "Não", "Agger/Aggilizador", "Quiver", "TEX/Teleport", "Segfy",
  "Segurolink", "Corretagem Fácil", "Infocap",
];

const segments = [
  "Automóvel Individual", "Residencial", "Empresarial (abaixo de R$30MM de IS)",
  "Empresarial (acima de R$30MM de IS)", "RD Máquinas e Equipamentos",
  "Garantia", "Automóvel Frota",
];

const documents = [
  { name: "comprovante-endereco", label: "Comprovante de endereço" },
  { name: "contrato-social", label: "Contrato social", hint: "Selecione a última atualização." },
  { name: "cartao-cnpj", label: "Cartão CNPJ" },
  {
    name: "dados-bancarios",
    label: "Comprovante de dados bancários",
    hint: "O comprovante deve mostrar agência, conta, razão social e CNPJ da corretora. Pode ser um extrato, cheque, captura do internet banking ou foto do cartão com os dados do cartão ocultos, em PDF.",
  },
  {
    name: "inscricao-municipal",
    label: "Inscrição municipal",
    hint: "Use um documento dentro da validade ou emitido nos últimos 180 dias.",
  },
  { name: "responsavel-socios", label: "Documento do responsável técnico e dos sócios", hint: "Pode selecionar mais de um arquivo.", multiple: true },
  { name: "documentos-adicionais", label: "Documentos e declarações adicionais", hint: "Pode selecionar mais de um arquivo.", optional: true, multiple: true },
];

export const cadastroSteps = [
  { id: "etapa-dados", label: "Dados da corretora" },
  { id: "etapa-perfil", label: "Perfil e seguradoras" },
  { id: "etapa-documentos", label: "Documentos em PDF" },
  { id: "etapa-consentimento", label: "Consentimento" },
] as const;

const hintClass = "text-sm leading-6 text-muted";
const choiceClass = "mt-0.5 size-5 shrink-0";

type Errors = Record<string, string>;
const ErrorsContext = createContext<Errors>({});

// Mensagens em português no lugar dos balões do navegador.
function messageFor(field: HTMLInputElement | HTMLTextAreaElement) {
  const v = field.validity;
  if (v.customError) return field.validationMessage;
  if (v.valueMissing) {
    if (field.type === "file") return "Selecione o arquivo em PDF.";
    if (field.type === "radio") return "Escolha uma opção.";
    if (field.type === "checkbox") return "Marque esta opção para continuar.";
    return "Preencha este campo.";
  }
  if (v.typeMismatch && field.type === "email") return "Digite um e-mail válido, como contato@corretora.com.br.";
  if (v.rangeUnderflow || v.rangeOverflow) return `Informe um valor entre ${field.getAttribute("min")} e ${field.getAttribute("max")}.`;
  if (v.badInput || v.stepMismatch) return "Digite apenas números.";
  return field.validationMessage || "Confira este campo.";
}

// Chave de erro: o nome do campo; num grupo de escolhas, o nome do grupo.
function invalidFields(root: ParentNode): Errors {
  const errors: Errors = {};
  root.querySelectorAll<HTMLElement>("[data-required-choices]").forEach(group => {
    const name = group.dataset.requiredChoices!;
    if (!group.querySelector("input:checked")) errors[name] = "Selecione pelo menos uma opção.";
  });
  root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input[name], textarea[name]").forEach(field => {
    if (field.closest("[data-required-choices]") && field.type === "checkbox") return;
    if (!errors[field.name] && !field.checkValidity()) errors[field.name] = messageFor(field);
  });
  return errors;
}

function describedBy(...ids: (string | false | undefined)[]) {
  return ids.filter(Boolean).join(" ") || undefined;
}

function FieldError({ name }: { name: string }) {
  const message = useContext(ErrorsContext)[name];
  if (!message) return null;
  return <p id={name + "-erro"} className="text-sm font-medium text-danger">{message}</p>;
}

function TextField({ label, name, hint, wrapperClassName = "", ...props }: ComponentProps<typeof Input> & {
  label: string;
  name: string;
  hint?: string;
  wrapperClassName?: string;
}) {
  const error = useContext(ErrorsContext)[name];
  return (
    <div className={cn("min-w-0 space-y-2", wrapperClassName)}>
      <Label htmlFor={name}>{label}</Label>
      {hint && <p id={name + "-hint"} className={hintClass}>{hint}</p>}
      <Input id={name} name={name} required aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hint && name + "-hint", error && name + "-erro")} {...props} />
      <FieldError name={name} />
    </div>
  );
}

function ChoiceGroup({ name, label, options, allowOther = false }: {
  name: string;
  label: string;
  options: readonly string[];
  allowOther?: boolean;
}) {
  const [other, setOther] = useState(false);
  const hintId = useId();
  const error = useContext(ErrorsContext)[name];
  const option = (value: string, extra?: ComponentProps<"input">) => (
    <label key={value} className="flex min-h-12 cursor-pointer items-start gap-3 rounded-xs border border-line bg-white px-3 py-3 text-[0.9375rem] leading-6 transition-colors hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist">
      <input type="checkbox" className={choiceClass} name={name} value={value} {...extra} />
      {value}
    </label>
  );

  return (
    <fieldset data-required-choices={name} className="min-w-0 space-y-3"
      aria-describedby={describedBy(hintId, error && name + "-erro")}>
      <legend className="text-[0.9375rem] font-semibold text-ink">{label}</legend>
      <p id={hintId} className={hintClass}>Marque uma ou mais opções.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map(value => option(value))}
        {allowOther && option("Outro", { checked: other, onChange: event => setOther(event.target.checked) })}
      </div>
      <FieldError name={name} />
      {other && <TextField label="Qual outra opção?" name={name + "-outro"} />}
    </fieldset>
  );
}

function PdfField({ name, label, hint, optional, multiple }: (typeof documents)[number]) {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<string[]>([]);
  const error = useContext(ErrorsContext)[name];

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const field = event.currentTarget;
    const selection = field.files;
    const selectedFiles = Array.from(selection ?? []);
    setFiles(selectedFiles.map(file => file.name));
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

    field.setCustomValidity(checks.every(Boolean) ? "" : "Selecione apenas arquivos PDF válidos.");
    field.dispatchEvent(new Event("validitychange", { bubbles: true }));
  }

  function clearFiles() {
    if (input.current) {
      input.current.value = "";
      input.current.setCustomValidity("");
      input.current.dispatchEvent(new Event("validitychange", { bubbles: true }));
      input.current.focus();
    }
    setFiles([]);
  }

  return (
    <div className="min-w-0 space-y-2 border-b border-line py-5 first:pt-0">
      <Label htmlFor={name}>{label}{optional && <span className="font-normal text-muted"> (opcional)</span>}</Label>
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
        aria-describedby={describedBy(hint && name + "-hint", error && name + "-erro")}
        onChange={handleFiles}
        className="h-auto min-h-12 cursor-pointer truncate px-2 py-2 file:mr-3 file:min-h-8 file:cursor-pointer file:rounded-xs file:border-0 file:bg-ink file:px-3 file:text-sm file:font-semibold file:text-white"
      />
      {files.length > 1 && (
        <ul aria-label="Arquivos selecionados" className="list-disc space-y-1 pl-5 text-sm text-muted">
          {files.map((file, index) => <li key={index} className="break-all">{file}</li>)}
        </ul>
      )}
      <FieldError name={name} />
      {files.length > 0 && (
        <Button type="button" variant="ghost" size="sm" className="-ml-2" onClick={clearFiles}>
          Limpar seleção
        </Button>
      )}
    </div>
  );
}

function Step({ index, title, children, done }: { index: number; title: string; children: React.ReactNode; done: boolean }) {
  const { id } = cadastroSteps[index];
  return (
    <section id={id} aria-labelledby={id + "-titulo"} className="scroll-mt-40 border-t-2 border-ink pt-6 lg:scroll-mt-28">
      <h2 id={id + "-titulo"} className="t-h3 flex items-center gap-3">
        <span aria-hidden="true" className={cn("grid size-8 shrink-0 place-items-center rounded-xs text-sm font-bold", done ? "bg-ink text-white" : "bg-brand text-ink")}>
          {done ? <Check className="size-4" /> : index + 1}
        </span>
        {title}
        {done && <span className="sr-only">(etapa completa)</span>}
      </h2>
      <div className="mt-6">{children}</div>
    </section>
  );
}

export function PartnerForm() {
  const form = useRef<HTMLFormElement>(null);
  const [simpleTax, setSimpleTax] = useState(false);
  const [validated, setValidated] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [done, setDone] = useState<boolean[]>(cadastroSteps.map(() => false));
  const [summary, setSummary] = useState(0);
  const summaryRef = useRef<HTMLDivElement>(null);

  // Recalcula o progresso e limpa erros que já foram corrigidos.
  const refresh = useCallback(() => {
    const root = form.current;
    if (!root) return;
    setDone(cadastroSteps.map(step => {
      const section = root.querySelector(`#${step.id}`);
      return section ? Object.keys(invalidFields(section)).length === 0 : false;
    }));
    setErrors(current => {
      if (!Object.keys(current).length) return current;
      const now = invalidFields(root);
      const next = Object.fromEntries(Object.entries(current).filter(([name]) => now[name]).map(([name]) => [name, now[name]]));
      return Object.entries(current).every(([name, message]) => next[name] === message) ? current : next;
    });
  }, []);

  useEffect(() => {
    const root = form.current;
    root?.addEventListener("validitychange", refresh);
    return () => root?.removeEventListener("validitychange", refresh);
  }, [refresh]);

  // Valida o campo quando a pessoa sai dele, não enquanto digita.
  function onBlur(event: React.FocusEvent<HTMLFormElement>) {
    const field = event.target as unknown as HTMLInputElement;
    if (!field.name || field.type === "checkbox" || field.type === "radio" || field.type === "file") return;
    if (!field.value && !errors[field.name]) return;
    const message = field.checkValidity() ? "" : messageFor(field);
    setErrors(current => {
      if ((current[field.name] ?? "") === message) return current;
      const next = { ...current };
      if (message) next[field.name] = message; else delete next[field.name];
      return next;
    });
  }

  function validateForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = invalidFields(event.currentTarget);
    setErrors(found);
    setSummary(Object.keys(found).length);
    refresh();
    if (Object.keys(found).length) {
      setValidated(false);
      requestAnimationFrame(() => summaryRef.current?.focus());
      return;
    }
    setValidated(true);
  }

  const completed = done.filter(Boolean).length;
  const current = Math.min(done.findIndex(step => !step) === -1 ? cadastroSteps.length - 1 : done.findIndex(step => !step), cadastroSteps.length - 1);

  return (
    <ErrorsContext.Provider value={errors}>
      <div className="grid gap-10 lg:grid-cols-12 lg:gap-8">
        <nav aria-label="Etapas do cadastro" className="sticky top-[6.75rem] z-30 -mx-5 border-b border-line bg-white/95 px-5 py-3 backdrop-blur lg:top-28 lg:col-span-3 lg:mx-0 lg:self-start lg:border-0 lg:bg-transparent lg:p-0">
          <p className="text-sm font-semibold text-ink" aria-live="polite">
            {completed === cadastroSteps.length ? "Todas as etapas completas" : `Etapa ${current + 1} de ${cadastroSteps.length}: ${cadastroSteps[current].label}`}
          </p>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden="true">
            <div className="h-full origin-left bg-ink transition-transform duration-500 ease-out" style={{ transform: `scaleX(${completed / cadastroSteps.length})` }} />
          </div>
          <ol className="mt-6 hidden space-y-1 lg:block">
            {cadastroSteps.map((step, index) => (
              <li key={step.id}>
                <a href={`#${step.id}`} aria-current={index === current ? "step" : undefined}
                  className={cn("flex min-h-11 items-center gap-3 rounded-xs px-2 text-[0.9375rem] text-ink-2 hover:bg-mist", index === current && "font-semibold text-ink")}>
                  <span aria-hidden="true" className={cn("grid size-6 shrink-0 place-items-center rounded-xs text-xs font-bold", done[index] ? "bg-ink text-white" : index === current ? "bg-brand text-ink" : "border border-field text-muted")}>
                    {done[index] ? <Check className="size-3.5" /> : index + 1}
                  </span>
                  {step.label}
                  {done[index] && <span className="sr-only">(completa)</span>}
                </a>
              </li>
            ))}
          </ol>
        </nav>

        {/* A prévia não deve enviar dados, mesmo antes de o JavaScript carregar. */}
        <form ref={form} method="dialog" noValidate onSubmit={validateForm} onBlur={onBlur}
          onInput={() => { setValidated(false); refresh(); }}
          // A escolha pode montar ou desmontar um campo obrigatório neste render.
          onChange={() => { requestAnimationFrame(refresh); }}
          className="space-y-14 lg:col-span-8 lg:col-start-5">
          {summary > 0 && Object.keys(errors).length > 0 && (
            <div ref={summaryRef} tabIndex={-1} role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4">
              <p className="font-semibold text-danger">{Object.keys(errors).length === 1 ? "Falta corrigir 1 campo." : `Faltam corrigir ${Object.keys(errors).length} campos.`}</p>
              <p className="mt-1 text-sm text-ink-2">Cada um está marcado em vermelho, com a explicação logo abaixo.</p>
            </div>
          )}

          <Step index={0} title="Dados da corretora" done={done[0]}>
            <div className="grid gap-5 sm:grid-cols-2">
              <TextField name="razao-social" label="Razão social" autoComplete="organization" wrapperClassName="sm:col-span-2" />
              <TextField name="cnpj" label="CNPJ" inputMode="numeric" placeholder="00.000.000/0000-00" />
              <TextField name="susep" label="SUSEP da corretora" inputMode="numeric" />
              <TextField name="telefone" label="Telefone da corretora" type="tel" autoComplete="tel" placeholder="(27) 0000-0000" />
              <TextField name="email" label="E-mail da corretora" type="email" autoComplete="email" placeholder="contato@corretora.com.br" />
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="endereco">Endereço completo</Label>
                <Textarea id="endereco" name="endereco" autoComplete="street-address" required className="min-h-24"
                  aria-invalid={errors.endereco ? true : undefined} aria-describedby={errors.endereco ? "endereco-erro" : undefined} />
                <FieldError name="endereco" />
              </div>
            </div>
          </Step>

          <Step index={1} title="Perfil e seguradoras" done={done[1]}>
            <div className="space-y-10">
              <ChoiceGroup name="seguradoras" label="Em quais seguradoras deseja se cadastrar?" options={cadastroInsurers} />
              <ChoiceGroup name="foco" label="Qual o foco da corretora?" options={segments} allowOther />
              <ChoiceGroup name="multicalculo" label="A corretora usa multicálculo? Se sim, qual?" options={multiQuotes} allowOther />
              <TextField name="producao" label="Produção da corretora no último ano" inputMode="decimal"
                placeholder="Ex.: R$ 100.000,00"
                hint="Valor aproximado de prêmio emitido no último ano. Esse dado ajuda a liberar o cadastro nas seguradoras." />
              <fieldset className="space-y-3" aria-describedby={errors.simples ? "simples-erro" : undefined}>
                <legend className="text-[0.9375rem] font-semibold text-ink">A corretora é optante pelo Simples?</legend>
                <div className="flex flex-wrap gap-2">
                  {["Sim", "Não"].map(option => (
                    <label key={option} className="flex min-h-12 min-w-28 cursor-pointer items-center gap-3 rounded-xs border border-line bg-white px-4 text-[0.9375rem] hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist">
                      <input className="size-5" type="radio" name="simples" value={option} required
                        onChange={() => setSimpleTax(option === "Sim")} />
                      {option}
                    </label>
                  ))}
                </div>
                <FieldError name="simples" />
                {simpleTax && <TextField name="aliquota-iss" label="Alíquota de ISS (%)" type="number"
                  min={2} max={5} step="any" inputMode="decimal" hint="Informe a alíquota entre 2% e 5%." />}
              </fieldset>
            </div>
          </Step>

          <Step index={2} title="Documentos em PDF" done={done[2]}>
            <p className={hintClass}>Todos os arquivos em PDF. Só os documentos adicionais são opcionais.</p>
            <div className="mt-5">
              {documents.map(document => <PdfField key={document.name} {...document} />)}
            </div>
          </Step>

          <Step index={3} title="Consentimento (LGPD)" done={done[3]}>
            <div id="partner-privacy-note" className="space-y-3 text-[0.9375rem] leading-7 text-ink-2">
              <p>Os dados e documentos do cadastro destinam-se exclusivamente ao credenciamento profissional junto às seguradoras parceiras da Schmid Assessoria. O tratamento deve preservar a segurança e o sigilo das informações, conforme a LGPD (Lei nº 13.709/2018).</p>
              <p>O consentimento pode ser revogado a qualquer momento mediante solicitação. Consulte a <Link href="/privacidade" className="link">política de privacidade</Link>.</p>
            </div>
            <label className="mt-6 flex cursor-pointer items-start gap-3 rounded-xs border border-line p-4 text-[0.9375rem] font-medium leading-6 has-[:checked]:border-ink has-[:checked]:bg-mist">
              <input type="checkbox" name="consentimento" className={choiceClass} required
                aria-invalid={errors.consentimento ? true : undefined}
                aria-describedby={describedBy("partner-privacy-note", errors.consentimento && "consentimento-erro")} />
              Li e autorizo o uso e o compartilhamento dos meus dados pessoais e profissionais com as seguradoras parceiras para fins de cadastro e credenciamento.
            </label>
            <div className="mt-2"><FieldError name="consentimento" /></div>
          </Step>

          <div className="space-y-4 border-t border-line pt-8">
            <Button type="submit" size="lg" className="w-full sm:w-auto">Validar o cadastro</Button>
            <p className={hintClass}>Todos os campos são obrigatórios, exceto os marcados como opcionais.</p>
            {validated && <p role="status" className="rounded-xs border border-ink bg-mist px-5 py-4 text-[0.9375rem] text-ink">
              <strong>Cadastro validado nesta página.</strong> Nenhum dado ou documento foi enviado: o envio pelo site ainda não está disponível.
            </p>}
          </div>
        </form>
      </div>
    </ErrorsContext.Provider>
  );
}
