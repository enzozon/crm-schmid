"use client";

import { useContext, type RefObject } from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  enderecoReceitaCompleto,
  formatarCep,
  type CampoEndereco,
  type CampoExigivel,
  type EnderecoNormalizado,
} from "@/lib/cadastro";
import type { CepSaida } from "@/lib/publico";
import {
  Aviso,
  choiceClass,
  describedBy,
  ErrorsContext,
  FieldError,
  hintClass,
  linhaPrincipalEndereco,
  linhaSecundariaEndereco,
  optionClass,
  TextField,
  type CampoEnderecoSemCep,
  type CampoInputConfig,
  type CamposTextoEstado,
  type CampoTextoNome,
  type EnderecoManualEstado,
} from "./comum";

export const MULTI_QUOTES = [
  "Não",
  "Agger/Aggilizador",
  "Quiver",
  "TEX/Teleport",
  "Segfy",
  "Segurolink",
  "Corretagem Fácil",
  "Infocap",
] as const;

export const SEGMENTS = [
  "Automóvel Individual",
  "Residencial",
  "Empresarial (abaixo de R$30MM de IS)",
  "Empresarial (acima de R$30MM de IS)",
  "RD Máquinas e Equipamentos",
  "Garantia",
  "Automóvel Frota",
] as const;

export const PIX_TIPOS = [
  ["cpf", "CPF"],
  ["cnpj", "CNPJ"],
  ["email", "E-mail"],
  ["telefone", "Telefone"],
  ["aleatoria", "Chave aleatória"],
] as const;

export const DADOS_CORRETORA_CAMPOS: readonly (CampoInputConfig & { name: CampoTextoNome })[] = [
  { name: "razao_social", label: "Razão social", autoComplete: "organization", span: true },
  { name: "susep", label: "SUSEP da corretora", inputMode: "numeric" },
  { name: "inscricao_municipal", label: "Inscrição municipal" },
  { name: "contato_nome", label: "Nome do contato", autoComplete: "name" },
  {
    name: "email",
    label: "E-mail da corretora",
    type: "email",
    autoComplete: "email",
    spellCheck: false,
    placeholder: "contato@corretora.com.br",
  },
  { name: "telefone", label: "Telefone", type: "tel", autoComplete: "tel", placeholder: "(27) 0000-0000" },
  { name: "whatsapp", label: "WhatsApp", type: "tel", placeholder: "(27) 90000-0000" },
];

export type CampoEnderecoConfig = {
  name: CampoEnderecoSemCep;
  label: string;
  autoComplete?: string;
  maxLength?: number;
};

export const ENDERECO_MANUAL_CAMPOS: readonly CampoEnderecoConfig[] = [
  { name: "logradouro", label: "Logradouro", autoComplete: "address-line1" },
  { name: "numero", label: "Número" },
  { name: "complemento", label: "Complemento", autoComplete: "address-line2" },
  { name: "bairro", label: "Bairro" },
  { name: "cidade", label: "Cidade", autoComplete: "address-level2" },
  { name: "uf", label: "UF", autoComplete: "address-level1", maxLength: 2 },
];

export const CAMPO_CEP_CONFIG: CampoInputConfig = {
  name: "cep",
  label: "CEP",
  inputMode: "numeric",
  autoComplete: "postal-code",
  placeholder: "00000-000",
};

function ChoiceGroup({
  name,
  label,
  options,
  required,
  selecionadas,
  aoAlternar,
}: {
  name: string;
  label: string;
  options: readonly (readonly [string, string])[];
  required: boolean;
  selecionadas: readonly string[];
  aoAlternar: (valor: string, marcado: boolean) => void;
}) {
  const error = useContext(ErrorsContext)[name];
  return (
    <fieldset
      data-required-choices={required ? name : undefined}
      className="min-w-0 space-y-3"
      aria-describedby={describedBy(name + "-hint", error && name + "-erro")}
    >
      <legend className="text-[0.9375rem] font-semibold text-tinta">
        {label}
        {!required && <span className="font-normal text-tinta-suave"> (opcional)</span>}
      </legend>
      <p id={name + "-hint"} className={hintClass}>
        Marque uma ou mais opções.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map(([value, text]) => (
          <label key={value} className={optionClass}>
            <input
              type="checkbox"
              className={choiceClass}
              name={name}
              value={value}
              checked={selecionadas.includes(value)}
              onChange={(e) => aoAlternar(value, e.target.checked)}
            />
            {text}
          </label>
        ))}
      </div>
      <FieldError name={name} />
    </fieldset>
  );
}

export interface EtapaDadosProps {
  tituloRef: RefObject<HTMLHeadingElement | null>;
  exigido: (nome: CampoExigivel) => boolean;
  camposTexto: CamposTextoEstado;
  aoMudarTexto: (nome: CampoTextoNome, valor: string) => void;
  enderecoReceita: EnderecoNormalizado | null;
  cepDigitado: string;
  cepStatus: "ocioso" | "buscando" | "ok" | "erro";
  cepErro: string;
  cepObrigatorio: boolean;
  enderecoCep: CepSaida | null;
  modoManualEndereco: boolean;
  camposEnderecoLiberados: ReadonlySet<CampoEndereco>;
  enderecoManualValores: EnderecoManualEstado;
  aoDigitarCep: (valor: string) => void;
  aoBuscarCep: (valor: string) => void;
  aoMudarEnderecoManual: (nome: CampoEnderecoSemCep, valor: string) => void;
  foco: string[];
  multicalculo: string[];
  aoAlternarFoco: (valor: string, marcado: boolean) => void;
  aoAlternarMulticalculo: (valor: string, marcado: boolean) => void;
  simples: "sim" | "nao" | null;
  iss: string;
  aoMudarSimples: (valor: "sim" | "nao") => void;
  aoMudarIss: (valor: string) => void;
  pagamento: "conta" | "pix";
  aoMudarPagamento: (valor: "conta" | "pix") => void;
  aoVoltar: () => void;
  aoAvancar: () => void;
}

export function EtapaDados({
  tituloRef,
  exigido,
  camposTexto,
  aoMudarTexto,
  enderecoReceita,
  cepDigitado,
  cepStatus,
  cepErro,
  cepObrigatorio,
  enderecoCep,
  modoManualEndereco,
  camposEnderecoLiberados,
  enderecoManualValores,
  aoDigitarCep,
  aoBuscarCep,
  aoMudarEnderecoManual,
  foco,
  multicalculo,
  aoAlternarFoco,
  aoAlternarMulticalculo,
  simples,
  iss,
  aoMudarSimples,
  aoMudarIss,
  pagamento,
  aoMudarPagamento,
  aoVoltar,
  aoAvancar,
}: EtapaDadosProps) {
  const errors = useContext(ErrorsContext);
  const receitaCompleta = enderecoReceitaCompleto(enderecoReceita);

  return (
    <section id="etapa-dados" aria-labelledby="etapa-dados-titulo" className="space-y-8">
      <div className="space-y-2">
        <h2
          ref={tituloRef}
          tabIndex={-1}
          id="etapa-dados-titulo"
          className="t-h2 scroll-mt-36 text-tinta outline-none"
        >
          <span className="sr-only">Etapa 3 de 5 — </span>Dados da corretora
        </h2>
        <p className="t-body max-w-[58ch]">
          Confira os dados preenchidos automaticamente e complete os campos pedidos pelas seguradoras selecionadas.
        </p>
      </div>

      {/* Bloco 1: Identificação e contato */}
      <div className="grid gap-5 sm:grid-cols-2">
        {DADOS_CORRETORA_CAMPOS.map((c) => (
          <TextField
            key={c.name}
            {...c}
            value={camposTexto[c.name]}
            onChange={(e) => aoMudarTexto(c.name, e.target.value)}
            required={c.name === "razao_social" || exigido(c.name as CampoExigivel)}
          />
        ))}
      </div>

      {/* Bloco 2: Endereço */}
      <fieldset className="min-w-0 space-y-4 border-t border-linha pt-7">
        <legend className="text-[0.9375rem] font-semibold text-tinta">Endereço</legend>

        {receitaCompleta && enderecoReceita ? (
          (() => {
            const cepEditavel = camposEnderecoLiberados.has("cep");
            const camposOcultos = ENDERECO_MANUAL_CAMPOS.filter(
              (c) => Boolean(enderecoReceita[c.name]) && !camposEnderecoLiberados.has(c.name),
            );
            const camposEditaveis = ENDERECO_MANUAL_CAMPOS.filter(
              (c) => !enderecoReceita[c.name] || camposEnderecoLiberados.has(c.name),
            );
            const linhaPrincipal = linhaPrincipalEndereco(enderecoReceita);
            const linhaSecundaria = linhaSecundariaEndereco(enderecoReceita);
            return (
              <div key="endereco-receita" className="space-y-4">
                <div
                  data-endereco-origem="receita"
                  className="rounded-xs border border-dourado/40 bg-fundo px-4 py-3.5 text-[0.9375rem] leading-6 text-tinta"
                >
                  <p className="text-xs font-semibold uppercase tracking-wide text-dourado">
                    Endereço da Receita
                  </p>
                  {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                  {linhaSecundaria && <p className="text-tinta-2">{linhaSecundaria}</p>}
                </div>
                {!cepEditavel && <input type="hidden" name="cep" value={enderecoReceita.cep} />}
                {camposOcultos.map((c) => (
                  <input
                    key={`receita-hidden-${c.name}`}
                    type="hidden"
                    name={c.name}
                    value={enderecoReceita[c.name]}
                  />
                ))}
                {(cepEditavel || camposEditaveis.length > 0) && (
                  <div className="grid gap-5 sm:grid-cols-2">
                    {cepEditavel && (
                      <TextField
                        key="receita-cep"
                        {...CAMPO_CEP_CONFIG}
                        value={cepDigitado || formatarCep(enderecoReceita.cep)}
                        onChange={(e) => aoDigitarCep(e.target.value)}
                        required={exigido("cep")}
                      />
                    )}
                    {camposEditaveis.map((c) => (
                      <TextField
                        key={`receita-${c.name}`}
                        {...c}
                        value={enderecoManualValores[c.name]}
                        onChange={(e) => aoMudarEnderecoManual(c.name, e.target.value)}
                        required={exigido(c.name)}
                      />
                    ))}
                  </div>
                )}
              </div>
            );
          })()
        ) : (
          <div key="endereco-cep" className="space-y-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="min-w-0 max-w-xs flex-1 space-y-2">
                <Label htmlFor="cep">
                  CEP{!cepObrigatorio && <span className="font-normal text-tinta-suave"> (opcional)</span>}
                </Label>
                <p id="cep-hint" className={hintClass}>
                  Digite o CEP para preencher rua, bairro, cidade e UF automaticamente.
                </p>
                <Input
                  id="cep"
                  name="cep"
                  inputMode="numeric"
                  autoComplete="postal-code"
                  placeholder="00000-000"
                  required={cepObrigatorio}
                  value={cepDigitado}
                  onChange={(e) => aoDigitarCep(e.target.value)}
                  aria-invalid={errors.cep ? true : undefined}
                  aria-describedby={describedBy("cep-hint", errors.cep && "cep-erro")}
                  className="tabular-nums"
                />
                <FieldError name="cep" />
              </div>
              <Button
                type="button"
                variant="outline"
                onClick={() => aoBuscarCep(cepDigitado)}
                disabled={cepStatus === "buscando"}
              >
                {cepStatus === "buscando" ? "Buscando CEP…" : "Buscar CEP"}
              </Button>
            </div>
            <div aria-live="polite" className="space-y-3">
              {cepStatus === "buscando" && (
                <p role="status" className={hintClass}>
                  Buscando endereço pelo CEP…
                </p>
              )}
              {cepErro && <Aviso tom="erro">{cepErro}</Aviso>}
            </div>

            {enderecoCep && !modoManualEndereco
              ? (() => {
                  const combinado: Omit<EnderecoNormalizado, "cep"> = {
                    logradouro: enderecoCep.logradouro || enderecoReceita?.logradouro || "",
                    numero: enderecoReceita?.numero || "",
                    complemento: enderecoReceita?.complemento || "",
                    bairro: enderecoCep.bairro || enderecoReceita?.bairro || "",
                    cidade: enderecoCep.cidade || enderecoReceita?.cidade || "",
                    uf: enderecoCep.uf || enderecoReceita?.uf || "",
                  };
                  const camposOcultos = ENDERECO_MANUAL_CAMPOS.filter(
                    (c) => Boolean(combinado[c.name]) && !camposEnderecoLiberados.has(c.name),
                  );
                  const camposEditaveis = ENDERECO_MANUAL_CAMPOS.filter(
                    (c) => !combinado[c.name] || camposEnderecoLiberados.has(c.name),
                  );
                  const linhaPrincipal = linhaPrincipalEndereco(combinado);
                  const linhaSecundaria = linhaSecundariaEndereco(combinado);
                  return (
                    <div key="endereco-cep-ok" className="space-y-4">
                      <div
                        data-endereco-origem="cep"
                        className="rounded-xs border border-dourado/40 bg-fundo px-4 py-3.5 text-[0.9375rem] leading-6 text-tinta"
                      >
                        <p className="text-xs font-semibold uppercase tracking-wide text-dourado">
                          Endereço pelo CEP
                        </p>
                        {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                        {linhaSecundaria && <p className="text-tinta-2">{linhaSecundaria}</p>}
                      </div>
                      {camposOcultos.map((c) => (
                        <input
                          key={`cep-hidden-${c.name}`}
                          type="hidden"
                          name={c.name}
                          value={combinado[c.name]}
                        />
                      ))}
                      {camposEditaveis.length > 0 && (
                        <div className="grid gap-5 sm:grid-cols-2">
                          {camposEditaveis.map((c) => (
                            <TextField
                              key={`cep-${c.name}`}
                              {...c}
                              value={enderecoManualValores[c.name]}
                              onChange={(e) => aoMudarEnderecoManual(c.name, e.target.value)}
                              required={exigido(c.name)}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })()
              : (() => {
                  const temParcialReceita = Boolean(
                    enderecoReceita && ENDERECO_MANUAL_CAMPOS.some((c) => Boolean(enderecoReceita[c.name])),
                  );
                  const camposOcultos = enderecoReceita
                    ? ENDERECO_MANUAL_CAMPOS.filter(
                        (c) => Boolean(enderecoReceita[c.name]) && !camposEnderecoLiberados.has(c.name),
                      )
                    : [];
                  const camposEditaveis = ENDERECO_MANUAL_CAMPOS.filter((c) => {
                    if (camposEnderecoLiberados.has(c.name)) return true;
                    if (!modoManualEndereco) return false;
                    return !enderecoReceita?.[c.name];
                  });
                  const linhaPrincipal = enderecoReceita ? linhaPrincipalEndereco(enderecoReceita) : "";
                  const linhaSecundaria = enderecoReceita
                    ? linhaSecundariaEndereco({
                        bairro: enderecoReceita.bairro,
                        cidade: enderecoReceita.cidade,
                        uf: enderecoReceita.uf,
                      })
                    : "";
                  return (
                    <>
                      {temParcialReceita && (
                        <div
                          data-endereco-origem="receita-parcial"
                          className="rounded-xs border border-linha bg-fundo px-4 py-3.5 text-[0.9375rem] leading-6 text-tinta"
                        >
                          <p className="text-xs font-semibold uppercase tracking-wide text-tinta-suave">
                            Endereço parcial da Receita
                          </p>
                          {linhaPrincipal && <p className="mt-1 font-medium">{linhaPrincipal}</p>}
                          {linhaSecundaria && <p className="text-tinta-2">{linhaSecundaria}</p>}
                          {!modoManualEndereco && (
                            <p className="mt-1 text-sm text-tinta-suave">
                              Informe o CEP acima para completar o endereço.
                            </p>
                          )}
                        </div>
                      )}
                      {camposOcultos.map((c) => (
                        <input
                          key={`parcial-hidden-${c.name}`}
                          type="hidden"
                          name={c.name}
                          value={enderecoReceita![c.name]}
                        />
                      ))}
                      {camposEditaveis.length > 0 && (
                        <div key="endereco-manual" className="grid gap-5 sm:grid-cols-2">
                          {camposEditaveis.map((c) => (
                            <TextField
                              key={`manual-${c.name}`}
                              {...c}
                              value={enderecoManualValores[c.name]}
                              onChange={(e) => aoMudarEnderecoManual(c.name, e.target.value)}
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

      {/* Bloco 3: Perfil da corretora */}
      <div className="space-y-8 border-t border-linha pt-7">
        <ChoiceGroup
          name="foco"
          label="Qual o foco da corretora?"
          options={SEGMENTS.map((s) => [s, s] as const)}
          required={exigido("foco")}
          selecionadas={foco}
          aoAlternar={aoAlternarFoco}
        />

        <ChoiceGroup
          name="multicalculo"
          label="A corretora usa multicálculo? Se sim, qual?"
          options={MULTI_QUOTES.map((s) => [s, s] as const)}
          required={exigido("multicalculo")}
          selecionadas={multicalculo}
          aoAlternar={aoAlternarMulticalculo}
        />

        <TextField
          name="producao_ano"
          label="Produção da corretora no último ano"
          inputMode="decimal"
          placeholder="Ex.: R$ 100.000,00"
          hint="Valor aproximado de prêmio emitido no último ano."
          required={exigido("producao_ano")}
          value={camposTexto.producao_ano}
          onChange={(e) => aoMudarTexto("producao_ano", e.target.value)}
        />

        <fieldset className="space-y-3" aria-describedby={errors.simples ? "simples-erro" : undefined}>
          <legend className="text-[0.9375rem] font-semibold text-tinta">
            A corretora é optante pelo Simples?
            {!(exigido("simples") || exigido("aliquota_iss")) && (
              <span className="font-normal text-tinta-suave"> (opcional)</span>
            )}
          </legend>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["sim", "Sim"],
                ["nao", "Não"],
              ] as const
            ).map(([valor, texto]) => (
              <label
                key={valor}
                className="flex min-h-12 min-w-28 cursor-pointer items-center gap-3 rounded-xs border border-linha bg-fundo px-4 text-[0.9375rem] text-tinta transition-colors hover:border-dourado/60 has-[:checked]:border-dourado has-[:checked]:bg-superficie"
              >
                <input
                  className="size-5 accent-acao"
                  type="radio"
                  name="simples"
                  value={valor}
                  checked={simples === valor}
                  required={exigido("simples") || exigido("aliquota_iss")}
                  onChange={() => aoMudarSimples(valor)}
                />
                {texto}
              </label>
            ))}
          </div>
          <FieldError name="simples" />
          {simples === "sim" && (
            <>
              <TextField
                name="aliquota_iss"
                label="Alíquota de ISS (%)"
                type="number"
                min={0.01}
                max={5}
                step="any"
                inputMode="decimal"
                hint="Deve ser informado se houver incidência de ISS. Valor entre 0,01 e 5."
                required={exigido("aliquota_iss")}
                value={iss}
                onChange={(e) => aoMudarIss(e.target.value)}
              />
              {iss !== "" && Number(iss) > 0 && Number(iss) < 2 && (
                <p className="text-sm text-tinta-2">
                  Atenção: alíquota abaixo de 2%. Confira o valor antes de enviar.
                </p>
              )}
            </>
          )}
        </fieldset>
      </div>

      {/* Bloco 4: Dados bancários */}
      <fieldset
        className="min-w-0 space-y-4 border-t border-linha pt-7"
        aria-describedby={describedBy("pagamento-hint", errors.pagamento && "pagamento-erro")}
      >
        <legend className="text-[0.9375rem] font-semibold text-tinta">Dados bancários</legend>
        <p id="pagamento-hint" className={hintClass}>
          Informe a conta bancária (código do banco, agência, conta e dígito) ou a chave PIX (tipo e chave). O comprovante bancário é pedido na etapa de documentos.
        </p>
        <div className="flex flex-wrap gap-2">
          {(
            [
              ["conta", "Conta bancária"],
              ["pix", "PIX"],
            ] as const
          ).map(([valor, texto]) => (
            <label
              key={valor}
              className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xs border border-linha bg-fundo px-4 text-[0.9375rem] text-tinta transition-colors hover:border-dourado/60 has-[:checked]:border-dourado has-[:checked]:bg-superficie"
            >
              <input
                className="size-5 accent-acao"
                type="radio"
                name="pagamento"
                value={valor}
                checked={pagamento === valor}
                onChange={() => aoMudarPagamento(valor)}
              />
              {texto}
            </label>
          ))}
        </div>

        {pagamento === "conta" ? (
          <div key="pagamento-conta" className="grid gap-5 sm:grid-cols-4">
            <TextField
              key="banco_codigo"
              name="banco_codigo"
              label="Código do banco"
              inputMode="numeric"
              placeholder="341"
              required
              value={camposTexto.banco_codigo}
              onChange={(e) => aoMudarTexto("banco_codigo", e.target.value)}
            />
            <TextField
              key="agencia"
              name="agencia"
              label="Agência"
              inputMode="numeric"
              required
              value={camposTexto.agencia}
              onChange={(e) => aoMudarTexto("agencia", e.target.value)}
            />
            <TextField
              key="conta"
              name="conta"
              label="Conta"
              inputMode="numeric"
              required
              value={camposTexto.conta}
              onChange={(e) => aoMudarTexto("conta", e.target.value)}
            />
            <TextField
              key="digito"
              name="digito"
              label="Dígito"
              required
              maxLength={2}
              value={camposTexto.digito}
              onChange={(e) => aoMudarTexto("digito", e.target.value)}
            />
          </div>
        ) : (
          <div key="pagamento-pix" className="grid gap-5 sm:grid-cols-2">
            <div key="pix_tipo" className="min-w-0 space-y-2">
              <Label htmlFor="pix_tipo">Tipo de chave PIX</Label>
              <select
                id="pix_tipo"
                name="pix_tipo"
                required
                value={camposTexto.pix_tipo}
                onChange={(e) => aoMudarTexto("pix_tipo", e.target.value)}
                className="h-12 w-full rounded-xs border border-campo bg-fundo px-4 text-base text-tinta focus-visible:border-tinta focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] focus-visible:outline-none aria-[invalid=true]:border-perigo"
                aria-invalid={errors.pix_tipo ? true : undefined}
                aria-describedby={errors.pix_tipo ? "pix_tipo-erro" : undefined}
              >
                <option value="" disabled>
                  Escolha
                </option>
                {PIX_TIPOS.map(([valor, texto]) => (
                  <option key={valor} value={valor}>
                    {texto}
                  </option>
                ))}
              </select>
              <FieldError name="pix_tipo" />
            </div>
            <TextField
              key="pix_chave"
              name="pix_chave"
              label="Chave PIX"
              required
              autoComplete="off"
              spellCheck={false}
              value={camposTexto.pix_chave}
              onChange={(e) => aoMudarTexto("pix_chave", e.target.value)}
            />
          </div>
        )}
        <FieldError name="pagamento" />
      </fieldset>

      <div className="flex flex-col-reverse gap-3 border-t border-linha pt-6 sm:flex-row sm:items-center sm:justify-between">
        <Button type="button" variant="outline" onClick={aoVoltar} className="w-full sm:w-auto">
          <ArrowLeft aria-hidden="true" className="size-4" />
          Voltar
        </Button>
        <Button type="button" size="lg" onClick={aoAvancar} className="w-full sm:w-auto">
          Continuar
          <ArrowRight aria-hidden="true" className="size-5" />
        </Button>
      </div>
    </section>
  );
}
