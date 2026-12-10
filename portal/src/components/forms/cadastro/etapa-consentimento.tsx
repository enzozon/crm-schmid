"use client";

import { useContext, type ReactNode, type RefObject } from "react";
import Link from "next/link";
import { ArrowLeft, Send } from "lucide-react";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { Button } from "@/components/ui/button";
import { ITENS_ACEITE, textoCiencia } from "@/lib/cadastro";
import type { SeguradoraPublica } from "@/lib/publico";
import { Aviso, choiceClass, describedBy, ErrorsContext, FieldError, hintClass, type CamposTextoEstado, type CampoTextoNome } from "./comum";
import { DadosBancarios } from "./dados-bancarios";

function AceiteItem({
  name,
  checked,
  onChange,
  children,
}: {
  name: string;
  checked: boolean;
  onChange: (marcado: boolean) => void;
  children: ReactNode;
}) {
  const error = useContext(ErrorsContext)[name];
  return (
    <>
      <label className="flex cursor-pointer items-start gap-3 rounded-xs border border-linha bg-fundo p-4 text-[0.9375rem] font-medium leading-6 text-tinta transition-colors duration-150 hover:border-dourado/60 has-[:checked]:border-dourado has-[:checked]:bg-superficie">
        <input
          type="checkbox"
          name={name}
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          className={choiceClass}
          required
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? name + "-erro" : undefined}
        />
        <span>{children}</span>
      </label>
      <FieldError name={name} />
    </>
  );
}

export interface EtapaConsentimentoProps {
  tituloRef: RefObject<HTMLHeadingElement | null>;
  cnpj: string;
  razaoSocial: string;
  escolhidasInfo: SeguradoraPublica[];
  aceites: Record<string, boolean>;
  aoAlternarAceite: (chave: string, marcado: boolean) => void;
  captchaPedido: RefObject<TurnstileHandle | null>;
  aoTokenPedido: (token: string | null) => void;
  enviando: boolean;
  aviso: string;
  aoVoltar: () => void;
  camposTexto: CamposTextoEstado;
  aoMudarTexto: (nome: CampoTextoNome, valor: string) => void;
  pagamento: "conta" | "pix";
  aoMudarPagamento: (valor: "conta" | "pix") => void;
}

export function EtapaConsentimento({
  tituloRef,
  cnpj,
  razaoSocial,
  escolhidasInfo,
  aceites,
  aoAlternarAceite,
  captchaPedido,
  aoTokenPedido,
  enviando,
  aviso,
  aoVoltar,
  camposTexto,
  aoMudarTexto,
  pagamento,
  aoMudarPagamento,
}: EtapaConsentimentoProps) {
  const errors = useContext(ErrorsContext);

  return (
    <section id="etapa-consentimento" aria-labelledby="etapa-consentimento-titulo" className="space-y-6">
      <div className="space-y-2">
        <h2
          ref={tituloRef}
          tabIndex={-1}
          id="etapa-consentimento-titulo"
          className="t-h2 scroll-mt-36 text-tinta outline-none"
        >
          <span className="sr-only">Etapa 5 de 5 — </span>Pagamento, consentimento e envio
        </h2>
        <div id="consentimento-nota" className="space-y-2 text-[0.9375rem] leading-7 text-tinta-2">
          <p>
            Os dados e documentos do cadastro destinam-se exclusivamente ao credenciamento junto às seguradoras escolhidas, conforme a LGPD (Lei nº 13.709/2018). Consulte a{" "}
            <Link href="/privacidade" className="link">
              política de privacidade
            </Link>
            .
          </p>
        </div>
      </div>

      {/* Resumo compacto para conferência antes do envio */}
      <dl className="grid gap-3 rounded-xs border border-linha bg-fundo p-4 text-sm sm:grid-cols-3">
        <div className="min-w-0">
          <dt className="text-xs text-tinta-suave">CNPJ</dt>
          <dd className="mt-0.5 truncate font-medium tabular-nums text-tinta">{cnpj || "—"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-tinta-suave">Razão social</dt>
          <dd className="mt-0.5 truncate font-medium text-tinta">{razaoSocial || "—"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-tinta-suave">Seguradoras</dt>
          <dd className="mt-0.5 font-medium text-tinta">
            {escolhidasInfo.map((s) => s.nome).join(", ") || "—"}
          </dd>
        </div>
      </dl>

      <DadosBancarios
        camposTexto={camposTexto}
        aoMudarTexto={aoMudarTexto}
        pagamento={pagamento}
        aoMudarPagamento={aoMudarPagamento}
      />

      <fieldset
        className="space-y-3 border-t border-linha pt-7"
        aria-describedby={describedBy("consentimento-nota", errors.aceite && "aceite-erro")}
      >
        <legend className="sr-only">Itens do consentimento</legend>
        {ITENS_ACEITE.map((item) => {
          const chave = `aceite_${item.codigo}`;
          return (
            <AceiteItem
              key={item.codigo}
              name={chave}
              checked={Boolean(aceites[chave])}
              onChange={(marcado) => aoAlternarAceite(chave, marcado)}
            >
              {item.texto}
            </AceiteItem>
          );
        })}
        {escolhidasInfo.map((s) => {
          const chave = `ciencia_${s.seguradora}`;
          return (
            <AceiteItem
              key={s.seguradora}
              name={chave}
              checked={Boolean(aceites[chave])}
              onChange={(marcado) => aoAlternarAceite(chave, marcado)}
            >
              {textoCiencia(s.nome)}
            </AceiteItem>
          );
        })}
        <FieldError name="aceite" />
      </fieldset>

      <div className="space-y-4 border-t border-linha pt-6">
        <Turnstile ref={captchaPedido} action="pedido" onToken={aoTokenPedido} />
        <FieldError name="verificacao" />

        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
          <Button type="button" variant="outline" onClick={aoVoltar} className="w-full sm:w-auto">
            <ArrowLeft aria-hidden="true" className="size-4" />
            Voltar
          </Button>
          <Button type="submit" size="lg" className="w-full sm:w-auto" disabled={enviando}>
            <Send aria-hidden="true" className="size-4" />
            {enviando ? "Enviando…" : "Enviar cadastro"}
          </Button>
        </div>

        <p className={hintClass}>
          Os campos marcados como opcionais podem ficar em branco. Você pode enviar os documentos depois pelo link que mandamos por e-mail.
        </p>

        <div aria-live="assertive">{aviso && <Aviso tom="erro">{aviso}</Aviso>}</div>
      </div>
    </section>
  );
}
