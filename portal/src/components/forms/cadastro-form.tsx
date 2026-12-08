"use client";

import { createContext, useContext, useEffect, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { EnvioDocumentos } from "@/components/forms/envio-documentos";
import {
  ajudaDocumento, autopreenchimentoPorCnpj, campoDoFormulario, cnpjValido, ehCampoEndereco, enderecoDaReceita,
  enderecoReceitaCompleto, formatarCep, garantirComprovanteBancario, ITENS_ACEITE, mensagemErroCep, nomeDocumento,
  prepararPedido, soDigitos, textoCiencia, uniao, type CampoEndereco, type CampoExigivel, type Documento,
  type EnderecoNormalizado,
} from "@/lib/cadastro";
import { ErroPublico, publico, type CepSaida, type CnpjSaida, type SeguradoraPublica } from "@/lib/publico";
import { cn } from "@/lib/utils";

const multiQuotes = ["Não", "Agger/Aggilizador", "Quiver", "TEX/Teleport", "Segfy", "Segurolink", "Corretagem Fácil", "Infocap"];
const segments = [
  "Automóvel Individual", "Residencial", "Empresarial (abaixo de R$30MM de IS)",
  "Empresarial (acima de R$30MM de IS)", "RD Máquinas e Equipamentos", "Garantia", "Automóvel Frota",
];
const pixTipos = [["cpf", "CPF"], ["cnpj", "CNPJ"], ["email", "E-mail"], ["telefone", "Telefone"], ["aleatoria", "Chave aleatória"]] as const;

type Campo = { name: string; label: string; span?: boolean } & ComponentProps<typeof Input>;
const dadosCorretora: Campo[] = [
  { name: "razao_social", label: "Razão social", autoComplete: "organization", span: true },
  { name: "susep", label: "SUSEP da corretora", inputMode: "numeric" },
  { name: "inscricao_municipal", label: "Inscrição municipal" },
  { name: "contato_nome", label: "Nome do contato", autoComplete: "name" },
  { name: "email", label: "E-mail da corretora", type: "email", autoComplete: "email", spellCheck: false, placeholder: "contato@corretora.com.br" },
  { name: "telefone", label: "Telefone", type: "tel", autoComplete: "tel", placeholder: "(27) 0000-0000" },
  { name: "whatsapp", label: "WhatsApp", type: "tel", placeholder: "(27) 90000-0000" },
];
type CampoEnderecoManual = { name: Exclude<CampoEndereco, "cep">; label: string; autoComplete?: string; maxLength?: number };
const enderecoManual: CampoEnderecoManual[] = [
  { name: "logradouro", label: "Logradouro", autoComplete: "address-line1" },
  { name: "numero", label: "Número" },
  { name: "complemento", label: "Complemento", autoComplete: "address-line2" },
  { name: "bairro", label: "Bairro" },
  { name: "cidade", label: "Cidade", autoComplete: "address-level2" },
  { name: "uf", label: "UF", autoComplete: "address-level1", maxLength: 2 },
];
const campoCepConfig: Campo = {
  name: "cep", label: "CEP", inputMode: "numeric", autoComplete: "postal-code", placeholder: "00000-000",
};
const CAMPOS_ENDERECO_BUSCA: readonly CampoExigivel[] = ["cep", "logradouro", "bairro", "cidade", "uf"];

function linhaPrincipalEndereco(e: Pick<EnderecoNormalizado, "logradouro" | "numero" | "complemento">) {
  const ruaNumero = e.logradouro
    ? [e.logradouro, e.numero].filter(Boolean).join(", ")
    : e.numero
      ? `Nº ${e.numero}`
      : "";
  return [ruaNumero, e.complemento].filter(Boolean).join(" — ");
}

function linhaSecundariaEndereco(e: Pick<EnderecoNormalizado, "bairro" | "cidade" | "uf"> & { cep?: string }) {
  return [
    e.bairro,
    [e.cidade, e.uf].filter(Boolean).join("/"),
    e.cep ? `CEP ${formatarCep(e.cep)}` : "",
  ].filter(Boolean).join(" · ");
}

// campos não-controlados que a consulta do CNPJ preenche diretamente no DOM
const CAMPOS_AUTO = ["razao_social", "susep"];

const steps = [
  { id: "etapa-cnpj", label: "CNPJ" },
  { id: "etapa-seguradoras", label: "Seguradoras" },
  { id: "etapa-dados", label: "Dados da corretora" },
  { id: "etapa-documentos", label: "Documentos" },
  { id: "etapa-consentimento", label: "Consentimento" },
] as const;

const hintClass = "text-sm leading-6 text-muted";
const choiceClass = "mt-0.5 size-5 shrink-0";
const optionClass = "flex min-h-12 cursor-pointer items-start gap-3 rounded-xs border border-line bg-white px-3 py-3 text-[0.9375rem] leading-6 transition-colors hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist";

type Errors = Record<string, string>;
const ErrorsContext = createContext<Errors>({});

function messageFor(field: HTMLInputElement | HTMLSelectElement) {
  const v = field.validity;
  if (v.valueMissing) return field.type === "checkbox" ? "Marque esta opção para continuar." : field.type === "radio" ? "Escolha uma opção." : "Preencha este campo.";
  if (v.typeMismatch && field.type === "email") return "Digite um e-mail válido, como contato@corretora.com.br.";
  if (v.rangeUnderflow || v.rangeOverflow) return `Informe um valor entre ${field.getAttribute("min")} e ${field.getAttribute("max")}.`;
  if (v.badInput || v.stepMismatch) return "Digite apenas números.";
  return "Confira este campo.";
}

const describedBy = (...ids: (string | false | undefined)[]) => ids.filter(Boolean).join(" ") || undefined;

function FieldError({ name }: { name: string }) {
  const message = useContext(ErrorsContext)[name];
  return message ? <p id={name + "-erro"} className="text-sm font-medium text-danger">{message}</p> : null;
}

function TextField({ name, label, hint, required, span, ...props }: Campo & { hint?: string }) {
  const error = useContext(ErrorsContext)[name];
  return (
    <div className={cn("min-w-0 space-y-2", span && "sm:col-span-2")}>
      <Label htmlFor={name}>{label}{!required && <span className="font-normal text-muted"> (opcional)</span>}</Label>
      {hint && <p id={name + "-hint"} className={hintClass}>{hint}</p>}
      <Input id={name} name={name} required={required} aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hint && name + "-hint", error && name + "-erro")} {...props} />
      <FieldError name={name} />
    </div>
  );
}

function ChoiceGroup({ name, label, options, required }: { name: string; label: string; options: readonly (readonly [string, string])[]; required: boolean }) {
  const error = useContext(ErrorsContext)[name];
  return (
    <fieldset data-required-choices={required ? name : undefined} className="min-w-0 space-y-3" aria-describedby={describedBy(name + "-hint", error && name + "-erro")}>
      <legend className="text-[0.9375rem] font-semibold text-ink">{label}{!required && <span className="font-normal text-muted"> (opcional)</span>}</legend>
      <p id={name + "-hint"} className={hintClass}>Marque uma ou mais opções.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map(([value, text]) => (
          <label key={value} className={optionClass}>
            <input type="checkbox" className={choiceClass} name={name} value={value} />{text}
          </label>
        ))}
      </div>
      <FieldError name={name} />
    </fieldset>
  );
}

function Step({ index, title, children }: { index: number; title: string; children: ReactNode }) {
  const { id } = steps[index];
  return (
    <section id={id} aria-labelledby={id + "-titulo"} className="scroll-mt-40 border-t-2 border-ink pt-6 lg:scroll-mt-28">
      <h2 id={id + "-titulo"} className="t-h3 flex items-center gap-3">
        <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-xs bg-brand text-sm font-bold text-ink">{index + 1}</span>
        {title}
      </h2>
      <div className="mt-6">{children}</div>
    </section>
  );
}

function Aviso({ tom = "info", children }: { tom?: "info" | "erro"; children: ReactNode }) {
  return <div role={tom === "erro" ? "alert" : "status"} className={cn("rounded-xs border px-5 py-4 text-[0.9375rem] leading-6", tom === "erro" ? "border-danger bg-danger/5 text-ink" : "border-ink bg-mist text-ink")}>{children}</div>;
}

export const VOLTE_EM_INSTANTES = "O cadastro está fora do ar agora. Volte em instantes: o que você digitou continua nesta página.";

function mensagemDoErro(erro: unknown) {
  if (erro instanceof ErroPublico) {
    if (erro.foraDoAr) return VOLTE_EM_INSTANTES;
    if (erro.status === 403) return "A verificação de segurança falhou. Faça a verificação de novo e tente outra vez.";
    if (erro.status === 429) return "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.";
  }
  return "Não foi possível concluir agora. Confira os campos e tente de novo.";
}

/** Formulário real do cadastro (spec 017f): CNPJ -> seguradoras -> dados da união -> documentos -> aceite -> envio. */
export function CadastroForm() {
  const form = useRef<HTMLFormElement>(null);
  const resumo = useRef<HTMLDivElement>(null);
  const sucesso = useRef<HTMLHeadingElement>(null);
  const captchaCnpj = useRef<TurnstileHandle>(null);
  const captchaPedido = useRef<TurnstileHandle>(null);

  const [catalogo, setCatalogo] = useState<SeguradoraPublica[] | null>(null);
  const [erroCatalogo, setErroCatalogo] = useState(false);
  const [cnpj, setCnpj] = useState("");
  const [consulta, setConsulta] = useState<CnpjSaida | "buscando" | "erro" | null>(null);
  const [erroConsulta, setErroConsulta] = useState("");
  const [tokenCnpj, setTokenCnpj] = useState<string | null>(null);
  const [tokenPedido, setTokenPedido] = useState<string | null>(null);
  const [escolhidas, setEscolhidas] = useState<string[]>([]);
  const [simples, setSimples] = useState<"sim" | "nao" | null>(null);
  const [iss, setIss] = useState("");
  const [pagamento, setPagamento] = useState<"conta" | "pix">("conta");
  const [enderecoReceita, setEnderecoReceita] = useState<EnderecoNormalizado | null>(null);
  const [cepDigitado, setCepDigitado] = useState("");
  const [cepStatus, setCepStatus] = useState<"ocioso" | "buscando" | "ok" | "erro">("ocioso");
  const [cepErro, setCepErro] = useState("");
  const [enderecoCep, setEnderecoCep] = useState<CepSaida | null>(null);
  const [modoManualEndereco, setModoManualEndereco] = useState(false);
  const [camposEnderecoLiberados, setCamposEnderecoLiberados] = useState<ReadonlySet<CampoEndereco>>(() => new Set());
  // o que a pessoa digitou no endereço sobrevive à troca de bloco (nova busca de CEP, falha, Receita)
  const [enderecoDigitado, setEnderecoDigitado] = useState<Partial<Record<CampoEndereco, string>>>({});
  const geracaoCep = useRef(0);
  const ultimoCepConsultado = useRef("");
  const [errors, setErrors] = useState<Errors>({});
  const [aviso, setAviso] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [resultado, setResultado] = useState<{ protocolo: string; link: string; token: string; documentos: Documento[] } | null>(null);

  const buscarCatalogo = () => publico.requisitos().then(setCatalogo, () => setErroCatalogo(true));
  function carregarCatalogo() {
    setErroCatalogo(false);
    buscarCatalogo();
  }
  useEffect(() => { buscarCatalogo(); }, []);
  useEffect(() => { if (resultado) sucesso.current?.focus(); }, [resultado]);
  // nada fica guardado no navegador: avisa antes de sair com o formulário preenchido
  const sujo = useRef(false);
  useEffect(() => {
    if (resultado) return;
    const avisar = (e: BeforeUnloadEvent) => { if (sujo.current) e.preventDefault(); };
    window.addEventListener("beforeunload", avisar);
    return () => window.removeEventListener("beforeunload", avisar);
  }, [resultado]);

  const escolhidasInfo = (catalogo ?? []).filter(s => escolhidas.includes(s.seguradora));
  const { campos: exigidos, documentos } = uniao(catalogo ?? [], escolhidas);
  const documentosObrigatorios = garantirComprovanteBancario(documentos);
  const cnpjOk = cnpjValido(cnpj);
  const autopreenchimentoFalhou = consulta === "erro" || (typeof consulta === "object" && consulta !== null && (consulta.receita === "falha" || consulta.susep === "falha"));
  const receitaAusente = typeof consulta === "object" && consulta?.receita === "ausente";
  const receitaCompleta = enderecoReceitaCompleto(enderecoReceita);
  const cepObrigatorio = CAMPOS_ENDERECO_BUSCA.some(c => exigidos.has(c));

  // respostas e campos autopreenchidos valem só para o CNPJ digitado agora
  const auto = useRef(autopreenchimentoPorCnpj());
  function camposAtuais() {
    const elementos = form.current?.elements;
    return Object.fromEntries(CAMPOS_AUTO.map(nome => {
      const campo = elementos?.namedItem(nome);
      return [nome, campo instanceof HTMLInputElement ? campo.value : ""];
    }));
  }
  function gravar(valores: Record<string, string> | null) {
    const elementos = form.current?.elements;
    for (const [nome, valor] of Object.entries(valores ?? {})) {
      const campo = elementos?.namedItem(nome);
      if (campo instanceof HTMLInputElement) campo.value = valor;
    }
  }
  function digitouCnpj(valor: string) {
    setCnpj(valor);
    if (soDigitos(valor) === soDigitos(cnpj)) return;
    if (consulta === "buscando") captchaCnpj.current?.reset();
    gravar(auto.current.digitou(valor, camposAtuais()));
    if (enderecoReceita?.cep && soDigitos(cepDigitado) === soDigitos(enderecoReceita.cep)) {
      setCepDigitado("");
      ultimoCepConsultado.current = "";
    }
    setEnderecoReceita(null);
    setEnderecoDigitado({}); // endereço digitado era da corretora anterior
    setCamposEnderecoLiberados(new Set());
    setConsulta(null);
    setErroConsulta("");
  }

  async function buscarCep(valor: string) {
    const digitos = soDigitos(valor);
    if (digitos.length !== 8) {
      setErrors(e => ({ ...e, cep: "CEP inválido. Informe os 8 números." }));
      return;
    }
    setErrors(atual => {
      if (!atual.cep) return atual;
      const resto = { ...atual };
      delete resto.cep;
      return resto;
    });
    ultimoCepConsultado.current = digitos;
    const minhaGeracao = ++geracaoCep.current;
    setCepStatus("buscando");
    setCepErro("");
    try {
      const r = await publico.cep(digitos);
      if (minhaGeracao !== geracaoCep.current) return;
      const cepLimpo = r.cep || digitos;
      setCepDigitado(formatarCep(cepLimpo));
      setEnderecoCep({
        cep: cepLimpo,
        logradouro: r.logradouro?.trim() || "",
        bairro: r.bairro?.trim() || "",
        cidade: r.cidade?.trim() || "",
        uf: (r.uf?.trim() || "").toUpperCase(),
      });
      setCepStatus("ok");
      // campos que vêm do CEP passam a valer pela nova busca; número e complemento ficam
      setEnderecoDigitado(({ numero, complemento }) => ({ numero, complemento }));
      setModoManualEndereco(false);
      setCamposEnderecoLiberados(new Set());
    } catch (erro) {
      if (minhaGeracao !== geracaoCep.current) return;
      setEnderecoCep(null);
      setCepStatus("erro");
      setModoManualEndereco(true);
      setCepErro(mensagemErroCep(erro));
    }
  }

  function digitouCep(valor: string) {
    setCepDigitado(valor);
    setErrors(atual => {
      if (!atual.cep) return atual;
      const resto = { ...atual };
      delete resto.cep;
      return resto;
    });
    const digitos = soDigitos(valor);
    if (digitos !== ultimoCepConsultado.current) {
      geracaoCep.current++;
      if (enderecoCep || cepStatus !== "ocioso") {
        setEnderecoCep(null);
        setCepStatus("ocioso");
        setCepErro("");
      }
      if (digitos.length === 8) void buscarCep(digitos);
    }
  }

  async function buscarCnpj() {
    if (!cnpjOk) { setErrors(e => ({ ...e, cnpj: "CNPJ inválido. Confira os 14 números." })); return; }
    if (!tokenCnpj) { setErroConsulta("Faça a verificação de segurança ao lado do botão."); return; }
    setErrors(atual => { const resto = { ...atual }; delete resto.cnpj; return resto; });
    setErroConsulta("");
    setConsulta("buscando");
    const consultado = soDigitos(cnpj);
    const vigente = auto.current.iniciouConsulta();
    try {
      const r = await publico.cnpj(consultado, tokenCnpj);
      if (!vigente()) return;
      const valores = auto.current.respondeu(consultado, camposAtuais(), {
        razao_social: r.razao_social,
        susep: r.susep_codigo,
      });
      if (valores === null) return; // o CNPJ digitado já é outro: resposta antiga não preenche nada
      gravar(valores);
      const endReceita = r.receita === "ok" ? enderecoDaReceita(r.endereco) : null;
      setCamposEnderecoLiberados(new Set());
      if (endReceita) {
        geracaoCep.current++;
        ultimoCepConsultado.current = "";
        setEnderecoReceita(endReceita);
        setEnderecoDigitado({});
        setEnderecoCep(null);
        setModoManualEndereco(false);
        setCepErro("");
        setCepStatus("ocioso");
        if (!enderecoReceitaCompleto(endReceita)) {
          setCepDigitado(endReceita.cep ? formatarCep(endReceita.cep) : "");
        }
      } else {
        setEnderecoReceita(null);
      }
      setConsulta(r);
    } catch (erro) {
      if (!vigente()) return;
      setEnderecoReceita(null);
      setCamposEnderecoLiberados(new Set());
      setConsulta("erro");
      setErroConsulta(erro instanceof ErroPublico && (erro.status === 403 || erro.status === 429) ? mensagemDoErro(erro) : "Não conseguimos buscar os dados agora. Preencha à mão: o cadastro segue normalmente.");
    } finally {
      if (vigente()) captchaCnpj.current?.reset();
    }
  }

  function campoDigitavel(nome: Exclude<CampoEndereco, "cep">, base: string | null | undefined) {
    return {
      defaultValue: enderecoDigitado[nome] ?? (base || undefined),
      onChange: (e: { target: { value: string } }) => {
        const valor = e.target.value;
        setEnderecoDigitado(atual => ({ ...atual, [nome]: valor }));
      },
    };
  }

  function validar(root: HTMLFormElement): Errors {
    const found: Errors = {};
    if (!cnpjOk) found.cnpj = "CNPJ inválido. Confira os 14 números.";
    else if (receitaAusente) found.cnpj = "Este CNPJ não foi encontrado na Receita. Confira o número.";
    if (!escolhidas.length) found.seguradoras = "Escolha pelo menos uma seguradora.";
    root.querySelectorAll<HTMLElement>("[data-required-choices]").forEach(grupo => {
      const nome = grupo.dataset.requiredChoices!;
      if (!grupo.querySelector("input:checked")) found[nome] = "Selecione pelo menos uma opção.";
    });
    root.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input[name], select[name]").forEach(campo => {
      if (campo.name === "cnpj" || campo.closest("[data-required-choices]")) return;
      if (!found[campo.name] && !campo.checkValidity()) found[campo.name] = messageFor(campo);
    });
    if (!receitaCompleta && !enderecoCep && !modoManualEndereco && cepObrigatorio && !found.cep) {
      found.cep = cepDigitado.trim() ? "Busque o CEP para preencher o endereço." : "Informe o CEP para preencher o endereço.";
    }
    if (!tokenPedido) found.verificacao = "Faça a verificação de segurança antes de enviar.";
    return found;
  }

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const root = event.currentTarget;
    setAviso("");
    const found = validar(root);
    setErrors(found);
    if (Object.keys(found).length) { requestAnimationFrame(() => resumo.current?.focus()); return; }
    setEnviando(true);
    try {
      const pedido = await prepararPedido(
        root, { cnpj, seguradoras: escolhidas, autopreenchimentoFalhou }, escolhidasInfo,
      );
      const r = await publico.criarPedido(pedido, tokenPedido!);
      // D8: o link "completar" aparece só aqui; o token vai no fragmento (não chega ao servidor nem ao log)
      setResultado({ protocolo: r.protocolo, link: `${window.location.origin}/cadastro/completar#${r.token}`, token: r.token, documentos: documentosObrigatorios });
    } catch (erro) {
      if (erro instanceof ErroPublico && erro.status === 422 && erro.campo) {
        const nome = campoDoFormulario(erro.campo);
        if (ehCampoEndereco(nome)) {
          setCamposEnderecoLiberados(atual => (atual.has(nome) ? atual : new Set([...atual, nome])));
        }
        setErrors({ [nome]: "Confira este campo." });
        requestAnimationFrame(() => resumo.current?.focus());
      } else {
        setAviso(mensagemDoErro(erro));
      }
    } finally {
      captchaPedido.current?.reset();
      setEnviando(false);
    }
  }

  if (resultado) return <CadastroEnviado {...resultado} titulo={sucesso} />;

  const nErros = Object.keys(errors).length;
  const exigido = (nome: CampoExigivel) => exigidos.has(nome);

  return (
    <ErrorsContext.Provider value={errors}>
      <div className="grid gap-10 lg:grid-cols-12 lg:gap-8">
        <nav aria-label="Etapas do cadastro" className="hidden lg:col-span-3 lg:block lg:self-start lg:sticky lg:top-28">
          <ol className="space-y-1">
            {steps.map((step, index) => (
              <li key={step.id}>
                <a href={`#${step.id}`} className="flex min-h-11 items-center gap-3 rounded-xs px-2 text-[0.9375rem] text-ink-2 hover:bg-mist">
                  <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-xs border border-field text-xs font-bold text-muted">{index + 1}</span>
                  {step.label}
                </a>
              </li>
            ))}
          </ol>
        </nav>

        <form ref={form} method="dialog" noValidate onSubmit={enviar} onInput={() => { sujo.current = true; }} className="space-y-14 lg:col-span-8 lg:col-start-5">
          <noscript>
            <p role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4 text-[0.9375rem] leading-6 text-ink">
              Ative o JavaScript para enviar o cadastro.
            </p>
          </noscript>
          {nErros > 0 && (
            <div ref={resumo} tabIndex={-1} role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4">
              <p className="font-semibold text-danger">{nErros === 1 ? "Falta corrigir 1 campo." : `Faltam corrigir ${nErros} campos.`}</p>
              <p className="mt-1 text-sm text-ink-2">Cada um está marcado em vermelho, com a explicação logo abaixo.</p>
            </div>
          )}

          <Step index={0} title="CNPJ da corretora">
            <div className="space-y-4">
              <div className="min-w-0 max-w-md space-y-2">
                <Label htmlFor="cnpj">CNPJ</Label>
                <p id="cnpj-hint" className={hintClass}>Buscamos a razão social, o endereço e a SUSEP para você conferir.</p>
                <Input id="cnpj" name="cnpj" inputMode="numeric" autoComplete="off" spellCheck={false} placeholder="00.000.000/0000-00" required
                  value={cnpj} onChange={e => digitouCnpj(e.target.value)}
                  aria-invalid={errors.cnpj ? true : undefined} aria-describedby={describedBy("cnpj-hint", errors.cnpj && "cnpj-erro")} />
                <FieldError name="cnpj" />
              </div>
              <Turnstile ref={captchaCnpj} action="cnpj" onToken={setTokenCnpj} />
              <Button type="button" variant="dark" onClick={buscarCnpj} disabled={consulta === "buscando"}>
                {consulta === "buscando" ? "Buscando…" : "Buscar dados do CNPJ"}
              </Button>
              <div aria-live="polite" className="space-y-3">
                {erroConsulta && <Aviso tom="erro">{erroConsulta}</Aviso>}
                {typeof consulta === "object" && consulta !== null && <SituacaoCnpj consulta={consulta} />}
              </div>
            </div>
          </Step>

          <Step index={1} title="Seguradoras">
            {catalogo === null ? (
              erroCatalogo ? (
                <div className="space-y-3">
                  <Aviso tom="erro">{VOLTE_EM_INSTANTES}</Aviso>
                  <Button type="button" variant="outline" onClick={carregarCatalogo}>Tentar de novo</Button>
                </div>
              ) : <p role="status" className={hintClass}>Carregando as seguradoras…</p>
            ) : (
              <fieldset className="min-w-0 space-y-3" aria-describedby={describedBy("seguradoras-hint", errors.seguradoras && "seguradoras-erro")}>
                <legend className="text-[0.9375rem] font-semibold text-ink">Em quais seguradoras deseja se cadastrar?</legend>
                <p id="seguradoras-hint" className={hintClass}>Os campos e documentos pedidos abaixo mudam conforme a sua escolha.</p>
                <div className="grid gap-2 sm:grid-cols-2">
                  {catalogo.map(s => (
                    <label key={s.seguradora} className={optionClass}>
                      <input type="checkbox" className={choiceClass} checked={escolhidas.includes(s.seguradora)}
                        onChange={e => setEscolhidas(atual => e.target.checked ? [...atual, s.seguradora] : atual.filter(x => x !== s.seguradora))} />
                      {s.nome}
                    </label>
                  ))}
                </div>
                <FieldError name="seguradoras" />
              </fieldset>
            )}
          </Step>

          <Step index={2} title="Dados da corretora">
            <div className="space-y-10">
              <div className="grid gap-5 sm:grid-cols-2">
                {dadosCorretora.map(c => <TextField key={c.name} {...c} required={c.name === "razao_social" || exigido(c.name as CampoExigivel)} />)}
              </div>
              <fieldset className="min-w-0 space-y-4">
                <legend className="text-[0.9375rem] font-semibold text-ink">Endereço</legend>
                {receitaCompleta && enderecoReceita ? (() => {
                  const cepEditavel = camposEnderecoLiberados.has("cep");
                  const camposOcultos = enderecoManual.filter(
                    c => Boolean(enderecoReceita[c.name]) && !camposEnderecoLiberados.has(c.name),
                  );
                  const camposEditaveis = enderecoManual.filter(
                    c => !enderecoReceita[c.name] || camposEnderecoLiberados.has(c.name),
                  );
                  const linhaPrincipal = linhaPrincipalEndereco(enderecoReceita);
                  const linhaSecundaria = linhaSecundariaEndereco(enderecoReceita);
                  return (
                    <div key="endereco-receita" className="space-y-4">
                      <div data-endereco-origem="receita" className="rounded-xs border border-line bg-mist px-4 py-3 text-[0.9375rem] leading-6 text-ink">
                        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Endereço da Receita</p>
                        {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                        {linhaSecundaria && <p className="text-ink-2">{linhaSecundaria}</p>}
                      </div>
                      {!cepEditavel && <input type="hidden" name="cep" value={enderecoReceita.cep} />}
                      {camposOcultos.map(c => (
                        <input key={`receita-hidden-${c.name}`} type="hidden" name={c.name} value={enderecoReceita[c.name]} />
                      ))}
                      {(cepEditavel || camposEditaveis.length > 0) && (
                        <div className="grid gap-5 sm:grid-cols-2">
                          {cepEditavel && (
                            <TextField
                              key="receita-cep"
                              {...campoCepConfig}
                              defaultValue={formatarCep(enderecoReceita.cep)}
                              required={exigido("cep")}
                            />
                          )}
                          {camposEditaveis.map(c => (
                            <TextField
                              key={`receita-${c.name}`}
                              {...c}
                              {...campoDigitavel(c.name, enderecoReceita[c.name])}
                              required={exigido(c.name)}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })() : (
                  <div key="endereco-cep" className="space-y-4">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                      <div className="min-w-0 max-w-xs flex-1 space-y-2">
                        <Label htmlFor="cep">CEP{!cepObrigatorio && <span className="font-normal text-muted"> (opcional)</span>}</Label>
                        <p id="cep-hint" className={hintClass}>Digite o CEP para preencher rua, bairro, cidade e UF automaticamente.</p>
                        <Input id="cep" name="cep" inputMode="numeric" autoComplete="postal-code" placeholder="00000-000"
                          required={cepObrigatorio} value={cepDigitado} onChange={e => digitouCep(e.target.value)}
                          aria-invalid={errors.cep ? true : undefined}
                          aria-describedby={describedBy("cep-hint", errors.cep && "cep-erro")} />
                        <FieldError name="cep" />
                      </div>
                      <Button type="button" variant="outline" onClick={() => buscarCep(cepDigitado)} disabled={cepStatus === "buscando"}>
                        {cepStatus === "buscando" ? "Buscando CEP…" : "Buscar CEP"}
                      </Button>
                    </div>
                    <div aria-live="polite" className="space-y-3">
                      {cepStatus === "buscando" && <p role="status" className={hintClass}>Buscando endereço pelo CEP…</p>}
                      {cepErro && <Aviso tom="erro">{cepErro}</Aviso>}
                    </div>
                    {enderecoCep && !modoManualEndereco ? (() => {
                      const combinado: Omit<EnderecoNormalizado, "cep"> = {
                        logradouro: enderecoCep.logradouro || enderecoReceita?.logradouro || "",
                        numero: enderecoReceita?.numero || "",
                        complemento: enderecoReceita?.complemento || "",
                        bairro: enderecoCep.bairro || enderecoReceita?.bairro || "",
                        cidade: enderecoCep.cidade || enderecoReceita?.cidade || "",
                        uf: enderecoCep.uf || enderecoReceita?.uf || "",
                      };
                      const camposOcultos = enderecoManual.filter(
                        c => Boolean(combinado[c.name]) && !camposEnderecoLiberados.has(c.name),
                      );
                      const camposEditaveis = enderecoManual.filter(
                        c => !combinado[c.name] || camposEnderecoLiberados.has(c.name),
                      );
                      const linhaPrincipal = linhaPrincipalEndereco(combinado);
                      const linhaSecundaria = linhaSecundariaEndereco(combinado);
                      return (
                        <div key="endereco-cep-ok" className="space-y-4">
                          <div data-endereco-origem="cep" className="rounded-xs border border-line bg-mist px-4 py-3 text-[0.9375rem] leading-6 text-ink">
                            <p className="text-xs font-semibold uppercase tracking-wide text-muted">Endereço pelo CEP</p>
                            {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                            {linhaSecundaria && <p className="text-ink-2">{linhaSecundaria}</p>}
                          </div>
                          {camposOcultos.map(c => (
                            <input key={`cep-hidden-${c.name}`} type="hidden" name={c.name} value={combinado[c.name]} />
                          ))}
                          {camposEditaveis.length > 0 && (
                            <div className="grid gap-5 sm:grid-cols-2">
                              {camposEditaveis.map(c => (
                                <TextField
                                  key={`cep-${c.name}`}
                                  {...c}
                                  {...campoDigitavel(c.name, combinado[c.name])}
                                  required={exigido(c.name)}
                                />
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })() : (() => {
                      const temParcialReceita = Boolean(
                        enderecoReceita && enderecoManual.some(c => Boolean(enderecoReceita[c.name])),
                      );
                      const camposOcultos = enderecoReceita
                        ? enderecoManual.filter(c => Boolean(enderecoReceita[c.name]) && !camposEnderecoLiberados.has(c.name))
                        : [];
                      const camposEditaveis = enderecoManual.filter(c => {
                        if (camposEnderecoLiberados.has(c.name)) return true;
                        if (!modoManualEndereco) return false;
                        return !enderecoReceita?.[c.name];
                      });
                      const linhaPrincipal = enderecoReceita ? linhaPrincipalEndereco(enderecoReceita) : "";
                      const linhaSecundaria = enderecoReceita
                        ? linhaSecundariaEndereco({ bairro: enderecoReceita.bairro, cidade: enderecoReceita.cidade, uf: enderecoReceita.uf })
                        : "";
                      return (
                        <>
                          {temParcialReceita && (
                            <div data-endereco-origem="receita-parcial" className="rounded-xs border border-line bg-mist px-4 py-3 text-[0.9375rem] leading-6 text-ink">
                              <p className="text-xs font-semibold uppercase tracking-wide text-muted">Endereço parcial da Receita</p>
                              {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                              {linhaSecundaria && <p className="text-ink-2">{linhaSecundaria}</p>}
                              {!modoManualEndereco && (
                                <p className="mt-1 text-sm text-muted">Informe o CEP acima para completar o endereço.</p>
                              )}
                            </div>
                          )}
                          {camposOcultos.map(c => (
                            <input key={`parcial-hidden-${c.name}`} type="hidden" name={c.name} value={enderecoReceita![c.name]} />
                          ))}
                          {camposEditaveis.length > 0 && (
                            <div key="endereco-manual" className="grid gap-5 sm:grid-cols-2">
                              {camposEditaveis.map(c => (
                                <TextField
                                  key={`manual-${c.name}`}
                                  {...c}
                                  {...campoDigitavel(c.name, enderecoReceita?.[c.name])}
                                  required={exigido(c.name)}
                                />
                              ))}
                            </div>
                          )}
                        </>
                      );
                    })()}
                  </div>
                )}
              </fieldset>
              <ChoiceGroup name="foco" label="Qual o foco da corretora?" options={segments.map(s => [s, s] as const)} required={exigido("foco")} />
              <ChoiceGroup name="multicalculo" label="A corretora usa multicálculo? Se sim, qual?" options={multiQuotes.map(s => [s, s] as const)} required={exigido("multicalculo")} />
              <TextField name="producao_ano" label="Produção da corretora no último ano" inputMode="decimal" placeholder="Ex.: R$ 100.000,00"
                hint="Valor aproximado de prêmio emitido no último ano." required={exigido("producao_ano")} />
              <fieldset className="space-y-3" aria-describedby={errors.simples ? "simples-erro" : undefined}>
                <legend className="text-[0.9375rem] font-semibold text-ink">A corretora é optante pelo Simples?{!(exigido("simples") || exigido("aliquota_iss")) && <span className="font-normal text-muted"> (opcional)</span>}</legend>
                <div className="flex flex-wrap gap-2">
                  {([["sim", "Sim"], ["nao", "Não"]] as const).map(([valor, texto]) => (
                    <label key={valor} className="flex min-h-12 min-w-28 cursor-pointer items-center gap-3 rounded-xs border border-line bg-white px-4 text-[0.9375rem] hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist">
                      <input className="size-5" type="radio" name="simples" value={valor} required={exigido("simples") || exigido("aliquota_iss")} onChange={() => setSimples(valor)} />
                      {texto}
                    </label>
                  ))}
                </div>
                <FieldError name="simples" />
                {simples === "sim" && <>
                  <TextField name="aliquota_iss" label="Alíquota de ISS (%)" type="number" min={0.01} max={5} step="any" inputMode="decimal"
                    hint="Deve ser informado se houver incidência de ISS. Valor entre 0,01 e 5." required={exigido("aliquota_iss")}
                    value={iss} onChange={e => setIss(e.target.value)} />
                  {iss !== "" && Number(iss) > 0 && Number(iss) < 2 && <p className="text-sm text-ink-2">Atenção: alíquota abaixo de 2%. Confira o valor antes de enviar.</p>}
                </>}
              </fieldset>
              <fieldset className="min-w-0 space-y-4" aria-describedby={describedBy("pagamento-hint", errors.pagamento && "pagamento-erro")}>
                <legend className="text-[0.9375rem] font-semibold text-ink">Dados bancários</legend>
                <p id="pagamento-hint" className={hintClass}>Informe a conta bancária (código do banco, agência, conta e dígito) ou a chave PIX (tipo e chave). O comprovante bancário é pedido na etapa de documentos.</p>
                <div className="flex flex-wrap gap-2">
                  {([["conta", "Conta bancária"], ["pix", "PIX"]] as const).map(([valor, texto]) => (
                    <label key={valor} className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xs border border-line bg-white px-4 text-[0.9375rem] hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist">
                      <input className="size-5" type="radio" name="pagamento" value={valor} checked={pagamento === valor} onChange={() => setPagamento(valor)} />
                      {texto}
                    </label>
                  ))}
                </div>
                {pagamento === "conta" ? (
                  <div key="pagamento-conta" className="grid gap-5 sm:grid-cols-4">
                    <TextField key="banco_codigo" name="banco_codigo" label="Código do banco" inputMode="numeric" placeholder="341" required />
                    <TextField key="agencia" name="agencia" label="Agência" inputMode="numeric" required />
                    <TextField key="conta" name="conta" label="Conta" inputMode="numeric" required />
                    <TextField key="digito" name="digito" label="Dígito" required maxLength={2} />
                  </div>
                ) : (
                  <div key="pagamento-pix" className="grid gap-5 sm:grid-cols-2">
                    <div key="pix_tipo" className="min-w-0 space-y-2">
                      <Label htmlFor="pix_tipo">Tipo de chave PIX</Label>
                      <select id="pix_tipo" name="pix_tipo" required className="h-12 w-full rounded-xs border border-field bg-white px-4 text-base text-ink focus-visible:border-ink focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] focus-visible:outline-none aria-[invalid=true]:border-danger"
                        aria-invalid={errors.pix_tipo ? true : undefined} aria-describedby={errors.pix_tipo ? "pix_tipo-erro" : undefined} defaultValue="">
                        <option value="" disabled>Escolha</option>
                        {pixTipos.map(([valor, texto]) => <option key={valor} value={valor}>{texto}</option>)}
                      </select>
                      <FieldError name="pix_tipo" />
                    </div>
                    <TextField key="pix_chave" name="pix_chave" label="Chave PIX" required autoComplete="off" spellCheck={false} />
                  </div>
                )}
                <FieldError name="pagamento" />
              </fieldset>
            </div>
          </Step>

          <Step index={3} title="Documentos">
            <p className={hintClass}>Separe estes documentos em PDF, JPG ou PNG para anexar logo após enviar o cadastro. O comprovante bancário é sempre pedido.</p>
            <ul className="mt-4 space-y-3 text-[0.9375rem] leading-6 text-ink-2">
              {documentosObrigatorios.map(d => {
                const ajuda = ajudaDocumento(d.tipo);
                return (
                  <li key={d.tipo} className="flex gap-2">
                    <span aria-hidden="true" className="mt-2.5 size-1.5 shrink-0 bg-brand-ink" />
                    <div>
                      <span>{nomeDocumento(d.tipo)}{d.max > 1 && <span className="text-muted"> (até {d.max} arquivos)</span>}</span>
                      {ajuda && <p className="text-sm text-muted">{ajuda}</p>}
                    </div>
                  </li>
                );
              })}
            </ul>
          </Step>

          <Step index={4} title="Consentimento (LGPD)">
            <div id="consentimento-nota" className="space-y-3 text-[0.9375rem] leading-7 text-ink-2">
              <p>Os dados e documentos do cadastro destinam-se exclusivamente ao credenciamento junto às seguradoras escolhidas, conforme a LGPD (Lei nº 13.709/2018). Consulte a <Link href="/privacidade" className="link">política de privacidade</Link>.</p>
            </div>
            <fieldset className="mt-6 space-y-3" aria-describedby={describedBy("consentimento-nota", errors.aceite && "aceite-erro")}>
              <legend className="sr-only">Itens do consentimento</legend>
              {ITENS_ACEITE.map(item => (
                <AceiteItem key={item.codigo} name={`aceite_${item.codigo}`}>{item.texto}</AceiteItem>
              ))}
              {escolhidasInfo.map(s => (
                <AceiteItem key={s.seguradora} name={`ciencia_${s.seguradora}`}>{textoCiencia(s.nome)}</AceiteItem>
              ))}
              <FieldError name="aceite" />
            </fieldset>
          </Step>

          <div className="space-y-4 border-t border-line pt-8">
            <Turnstile ref={captchaPedido} action="pedido" onToken={setTokenPedido} />
            <FieldError name="verificacao" />
            <Button type="submit" size="lg" className="w-full sm:w-auto" disabled={enviando}>{enviando ? "Enviando…" : "Enviar cadastro"}</Button>
            <p className={hintClass}>Os campos marcados como opcionais podem ficar em branco.</p>
            <div aria-live="assertive">{aviso && <Aviso tom="erro">{aviso}</Aviso>}</div>
          </div>
        </form>
      </div>
    </ErrorsContext.Provider>
  );
}

function AceiteItem({ name, children }: { name: string; children: ReactNode }) {
  const error = useContext(ErrorsContext)[name];
  return <>
    <label className="flex cursor-pointer items-start gap-3 rounded-xs border border-line p-4 text-[0.9375rem] font-medium leading-6 has-[:checked]:border-ink has-[:checked]:bg-mist">
      <input type="checkbox" name={name} className={choiceClass} required aria-invalid={error ? true : undefined} aria-describedby={error ? name + "-erro" : undefined} />
      {children}
    </label>
    <FieldError name={name} />
  </>;
}

function SituacaoCnpj({ consulta }: { consulta: CnpjSaida }) {
  if (consulta.receita === "ausente") return <Aviso tom="erro">Este CNPJ não foi encontrado na Receita. Confira o número.</Aviso>;
  return (
    <Aviso>
      {consulta.receita === "ok" ? <p className="flex items-center gap-2"><Check aria-hidden="true" className="size-4" />Dados da Receita preenchidos abaixo. Confira antes de enviar.</p>
        : <p>Não conseguimos buscar os dados da Receita agora. Preencha à mão.</p>}
      {consulta.susep === "ok" && <p className="mt-1">SUSEP encontrada{consulta.susep_situacao ? ` (situação: ${consulta.susep_situacao})` : ""}.</p>}
      {consulta.susep === "ausente" && <p className="mt-1"><strong>Sem SUSEP:</strong> não encontramos registro na SUSEP para este CNPJ. O cadastro pode seguir.</p>}
      {consulta.susep === "falha" && <p className="mt-1">A consulta à SUSEP não respondeu. Informe o número à mão, se tiver.</p>}
    </Aviso>
  );
}

function CadastroEnviado({ protocolo, link, token, documentos, titulo }: { protocolo: string; link: string; token: string; documentos: Documento[]; titulo: React.RefObject<HTMLHeadingElement | null> }) {
  const [copiado, setCopiado] = useState(false);
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <h2 ref={titulo} tabIndex={-1} className="t-h2">Recebemos o seu cadastro</h2>
      <p className="t-lead">Protocolo <strong className="font-mono">{protocolo}</strong>. A equipe da Schmid confere os dados e entra em contato.</p>
      <div className="space-y-3 rounded-xs border border-brand bg-white px-5 py-4">
        <p className="font-semibold text-ink">Guarde este link: ele aparece só agora.</p>
        <p className={hintClass}>Com ele você adiciona outras seguradoras ao mesmo cadastro nos próximos 30 dias. Não compartilhe.</p>
        <Label htmlFor="link-completar">Link para completar o cadastro</Label>
        <Input id="link-completar" readOnly value={link} onFocus={e => e.currentTarget.select()} className="font-mono text-sm" />
        <Button type="button" variant="dark" size="sm" onClick={() => navigator.clipboard.writeText(link).then(() => setCopiado(true), () => setCopiado(false))}>Copiar link</Button>
        <p role="status" className="text-sm text-ink-2">{copiado ? "Link copiado." : ""}</p>
      </div>
      <EnvioDocumentos token={token} documentos={documentos} />
      <p className={hintClass}>Se faltar algum arquivo, envie depois pelo mesmo link.</p>
    </div>
  );
}
