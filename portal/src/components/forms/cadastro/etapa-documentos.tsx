"use client";

import type { RefObject } from "react";
import { ArrowLeft, ArrowRight, FileText, Mail } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ajudaDocumento, nomeDocumento, type Documento } from "@/lib/cadastro";

export interface EtapaDocumentosProps {
  tituloRef: RefObject<HTMLHeadingElement | null>;
  documentosObrigatorios: Documento[];
  aoVoltar: () => void;
  aoAvancar: () => void;
}

export function EtapaDocumentos({
  tituloRef,
  documentosObrigatorios,
  aoVoltar,
  aoAvancar,
}: EtapaDocumentosProps) {
  return (
    <section id="etapa-documentos" aria-labelledby="etapa-documentos-titulo" className="space-y-6">
      <div className="space-y-2">
        <h2
          ref={tituloRef}
          tabIndex={-1}
          id="etapa-documentos-titulo"
          className="t-h2 scroll-mt-36 text-tinta outline-none"
        >
          <span className="sr-only">Etapa 4 de 5 — </span>Documentos necessários
        </h2>
        <p className="t-body max-w-[58ch]">
          Separe estes documentos em PDF, JPG ou PNG (até 10 MB por arquivo) para anexar logo após enviar o cadastro. O comprovante bancário é sempre pedido.
        </p>
      </div>

      <ul className="space-y-3">
        {documentosObrigatorios.map((d) => {
          const ajuda = ajudaDocumento(d.tipo);
          return (
            <li
              key={d.tipo}
              className="flex items-start gap-3.5 rounded-xs border border-linha bg-fundo p-4"
            >
              <span
                aria-hidden="true"
                className="grid size-9 shrink-0 place-items-center rounded-xs border border-dourado/40 bg-superficie text-dourado"
              >
                <FileText className="size-4" />
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[0.9375rem] font-semibold text-tinta">
                    {nomeDocumento(d.tipo)}
                  </span>
                  <span className="rounded-xs border border-linha bg-superficie px-2 py-0.5 text-xs font-medium tabular-nums text-tinta-2">
                    {d.max > 1 ? `Até ${d.max} arquivos` : "1 arquivo"}
                  </span>
                </div>
                {ajuda && <p className="text-sm leading-6 text-tinta-2">{ajuda}</p>}
              </div>
            </li>
          );
        })}
      </ul>

      <div className="flex items-start gap-3 rounded-xs border border-dourado/40 bg-fundo px-4 py-3.5 text-sm leading-6 text-tinta-2">
        <Mail aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
        <p>
          Não está com tudo à mão agora? Você pode enviar os documentos depois pelo link que mandamos por e-mail.
        </p>
      </div>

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
