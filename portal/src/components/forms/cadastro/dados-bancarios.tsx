"use client";

import { useContext } from "react";
import { Label } from "@/components/ui/label";
import { describedBy, ErrorsContext, FieldError, hintClass, TextField, type CamposTextoEstado, type CampoTextoNome } from "./comum";

export const PIX_TIPOS = [
  ["cpf", "CPF"],
  ["cnpj", "CNPJ"],
  ["email", "E-mail"],
  ["telefone", "Telefone"],
  ["aleatoria", "Chave aleatória"],
] as const;

export interface DadosBancariosProps {
  camposTexto: CamposTextoEstado;
  aoMudarTexto: (nome: CampoTextoNome, valor: string) => void;
  pagamento: "conta" | "pix";
  aoMudarPagamento: (valor: "conta" | "pix") => void;
}

/** Conta ou PIX (spec 020, D-20-1): só na etapa 5, nunca no rascunho. */
export function DadosBancarios({ camposTexto, aoMudarTexto, pagamento, aoMudarPagamento }: DadosBancariosProps) {
  const errors = useContext(ErrorsContext);
  return (
    <fieldset
      className="min-w-0 space-y-4 border-t border-linha pt-7"
      aria-describedby={describedBy("pagamento-hint", errors.pagamento && "pagamento-erro")}
    >
      <legend className="text-[0.9375rem] font-semibold text-tinta">Dados bancários</legend>
      <p id="pagamento-hint" className={hintClass}>
        Informe a conta bancária (código do banco, agência, conta e dígito) ou a chave PIX (tipo e chave). O comprovante bancário é enviado depois, com os documentos.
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
  );
}
