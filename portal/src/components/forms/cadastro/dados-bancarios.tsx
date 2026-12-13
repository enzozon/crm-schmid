"use client";

import { useContext } from "react";
import { describedBy, ErrorsContext, hintClass, TextField, type CamposTextoEstado, type CampoTextoNome } from "./comum";

// spec 026: o Bradesco pede o dígito da agência para Banco do Brasil, Bradesco e Banrisul
const BANCOS_COM_DIGITO = new Set(["001", "237", "041"]);

export interface DadosBancariosProps {
  camposTexto: CamposTextoEstado;
  aoMudarTexto: (nome: CampoTextoNome, valor: string) => void;
}

/** Conta bancária (spec 020, D-20-1): só na etapa 5, nunca no rascunho. O PIX deixou de ser aceito. */
export function DadosBancarios({ camposTexto, aoMudarTexto }: DadosBancariosProps) {
  const errors = useContext(ErrorsContext);
  return (
    <fieldset
      className="min-w-0 space-y-4 border-t border-linha pt-7"
      aria-describedby={describedBy("conta-hint", errors.pagamento && "pagamento-erro")}
    >
      <legend className="text-[0.9375rem] font-semibold text-tinta">Dados bancários</legend>
      <p id="conta-hint" className={hintClass}>
        Informe a conta bancária (código do banco, agência, conta e dígito). O comprovante bancário é enviado depois, com os documentos.
      </p>
      <div className="grid gap-5 sm:grid-cols-5">
        <TextField
          name="banco_codigo"
          label="Código do banco"
          inputMode="numeric"
          placeholder="341"
          required
          value={camposTexto.banco_codigo}
          onChange={(e) => aoMudarTexto("banco_codigo", e.target.value)}
        />
        <TextField
          name="agencia"
          label="Agência"
          inputMode="numeric"
          required
          value={camposTexto.agencia}
          onChange={(e) => aoMudarTexto("agencia", e.target.value)}
        />
        <TextField
          name="agencia_digito"
          label="Dígito da agência"
          hint={BANCOS_COM_DIGITO.has(camposTexto.banco_codigo.trim().padStart(3, "0")) ? "O Bradesco pede o dígito da agência para este banco." : undefined}
          maxLength={1}
          pattern="[0-9Xx]"
          value={camposTexto.agencia_digito}
          onChange={(e) => aoMudarTexto("agencia_digito", e.target.value)}
        />
        <TextField
          name="conta"
          label="Conta"
          inputMode="numeric"
          required
          value={camposTexto.conta}
          onChange={(e) => aoMudarTexto("conta", e.target.value)}
        />
        <TextField
          name="digito"
          label="Dígito"
          required
          maxLength={2}
          value={camposTexto.digito}
          onChange={(e) => aoMudarTexto("digito", e.target.value)}
        />
      </div>
    </fieldset>
  );
}
