import type { ComponentProps, ReactNode } from "react";
import { createContext, useContext } from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatarCep, type CampoEndereco, type EnderecoNormalizado } from "@/lib/cadastro";
import { cn } from "@/lib/utils";

export type Errors = Record<string, string>;

export const ErrorsContext = createContext<Errors>({});

export type EtapaNumero = 1 | 2 | 3 | 4 | 5;

export const ETAPAS_CADASTRO = [
  { numero: 1 as EtapaNumero, id: "etapa-cnpj", curto: "CNPJ e contato", titulo: "CNPJ e contato" },
  { numero: 2 as EtapaNumero, id: "etapa-seguradoras", curto: "Seguradoras", titulo: "Escolha as seguradoras" },
  { numero: 3 as EtapaNumero, id: "etapa-dados", curto: "Dados", titulo: "Dados da corretora" },
  { numero: 4 as EtapaNumero, id: "etapa-documentos", curto: "Documentos", titulo: "Documentos necessários" },
  { numero: 5 as EtapaNumero, id: "etapa-consentimento", curto: "Pagamento e envio", titulo: "Pagamento, consentimento e envio" },
] as const;

export type CampoTextoNome =
  | "razao_social"
  | "susep"
  | "inscricao_municipal"
  | "contato_nome"
  | "email"
  | "telefone"
  | "whatsapp"
  | "producao_ano"
  | "banco_codigo"
  | "agencia"
  | "conta"
  | "digito"
  | "pix_tipo"
  | "pix_chave";

export type CamposTextoEstado = Record<CampoTextoNome, string>;

export const CAMPOS_TEXTO_INICIAL: CamposTextoEstado = {
  razao_social: "",
  susep: "",
  inscricao_municipal: "",
  contato_nome: "",
  email: "",
  telefone: "",
  whatsapp: "",
  producao_ano: "",
  banco_codigo: "",
  agencia: "",
  conta: "",
  digito: "",
  pix_tipo: "",
  pix_chave: "",
};

export type CampoEnderecoSemCep = Exclude<CampoEndereco, "cep">;
export type EnderecoManualEstado = Record<CampoEnderecoSemCep, string>;

export const ENDERECO_MANUAL_INICIAL: EnderecoManualEstado = {
  logradouro: "",
  numero: "",
  complemento: "",
  bairro: "",
  cidade: "",
  uf: "",
};

export const hintClass = "text-sm leading-6 text-tinta-suave";
export const choiceClass = "mt-0.5 size-5 shrink-0 accent-acao";
export const optionClass =
  "flex min-h-12 cursor-pointer items-start gap-3 rounded-xs border border-linha bg-fundo px-3.5 py-3 text-[0.9375rem] leading-6 text-tinta transition-colors duration-150 hover:border-dourado/60 has-[:checked]:border-dourado has-[:checked]:bg-superficie";

export function describedBy(...ids: (string | false | undefined)[]) {
  return ids.filter(Boolean).join(" ") || undefined;
}

export function FieldError({ name }: { name: string }) {
  const message = useContext(ErrorsContext)[name];
  return message ? (
    <p id={name + "-erro"} role="alert" className="text-sm font-medium text-perigo">
      {message}
    </p>
  ) : null;
}

export type CampoInputConfig = { name: string; label: string; span?: boolean } & ComponentProps<typeof Input>;

export function TextField({
  name,
  label,
  hint,
  required,
  span,
  ...props
}: CampoInputConfig & { hint?: string }) {
  const error = useContext(ErrorsContext)[name];
  return (
    <div className={cn("min-w-0 space-y-2", span && "sm:col-span-2")}>
      <Label htmlFor={name}>
        {label}
        {!required && <span className="font-normal text-tinta-suave"> (opcional)</span>}
      </Label>
      {hint && (
        <p id={name + "-hint"} className={hintClass}>
          {hint}
        </p>
      )}
      <Input
        id={name}
        name={name}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hint && name + "-hint", error && name + "-erro")}
        {...props}
      />
      <FieldError name={name} />
    </div>
  );
}

export function Aviso({ tom = "info", children }: { tom?: "info" | "erro"; children: ReactNode }) {
  return (
    <div
      role={tom === "erro" ? "alert" : "status"}
      className={cn(
        "rounded-xs border px-4 py-3.5 text-[0.9375rem] leading-6",
        tom === "erro"
          ? "border-perigo/60 bg-perigo/10 text-tinta"
          : "border-dourado/45 bg-superficie text-tinta",
      )}
    >
      {children}
    </div>
  );
}

export function linhaPrincipalEndereco(
  e: Pick<EnderecoNormalizado, "logradouro" | "numero" | "complemento">,
) {
  const ruaNumero = e.logradouro
    ? [e.logradouro, e.numero].filter(Boolean).join(", ")
    : e.numero
      ? `Nº ${e.numero}`
      : "";
  return [ruaNumero, e.complemento].filter(Boolean).join(" — ");
}

export function linhaSecundariaEndereco(
  e: Pick<EnderecoNormalizado, "bairro" | "cidade" | "uf"> & { cep?: string },
) {
  return [
    e.bairro,
    [e.cidade, e.uf].filter(Boolean).join("/"),
    e.cep ? `CEP ${formatarCep(e.cep)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function messageFor(field: HTMLInputElement | HTMLSelectElement) {
  const v = field.validity;
  if (v.valueMissing) {
    return field.type === "checkbox"
      ? "Marque esta opção para continuar."
      : field.type === "radio"
        ? "Escolha uma opção."
        : "Preencha este campo.";
  }
  if (v.typeMismatch && field.type === "email") {
    return "Digite um e-mail válido, como contato@corretora.com.br.";
  }
  if (v.rangeUnderflow || v.rangeOverflow) {
    return `Informe um valor entre ${field.getAttribute("min")} e ${field.getAttribute("max")}.`;
  }
  if (v.badInput || v.stepMismatch) return "Digite apenas números.";
  return "Confira este campo.";
}
