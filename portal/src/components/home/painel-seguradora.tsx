"use client";

import type { RefObject } from "react";
import Link from "next/link";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowUpRight, MessageCircle, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  especialistasDe,
  linkWhatsappSeguradora,
  ramosPorSeguradora,
  type InfoRamosSeguradora,
  type SeguradoraResumo,
} from "@/data/seguradoras-ramos";

export interface PainelSeguradoraProps {
  seguradora: SeguradoraResumo | null;
  aoFechar: () => void;
  gatilhoRef?: RefObject<HTMLElement | null>;
  /** Uso exclusivo em testes para validar a exibição condicional quando `validado: true`. */
  infoRamosOverride?: InfoRamosSeguradora;
}

export function PainelSeguradora({
  seguradora,
  aoFechar,
  gatilhoRef,
  infoRamosOverride,
}: PainelSeguradoraProps) {
  const especialistas = seguradora ? especialistasDe(seguradora.id) : [];
  const infoRamos = seguradora ? (infoRamosOverride ?? ramosPorSeguradora[seguradora.id]) : undefined;
  const mostrarRamos = Boolean(infoRamos?.validado);

  return (
    <Dialog.Root
      open={Boolean(seguradora)}
      onOpenChange={(aberto) => {
        if (!aberto) aoFechar();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[#05080F]/75 backdrop-blur-[2px] transition-opacity duration-200" />
        <Dialog.Content
          aria-describedby="painel-seguradora-desc"
          onCloseAutoFocus={(evento) => {
            if (gatilhoRef?.current) {
              evento.preventDefault();
              gatilhoRef.current.focus();
            }
          }}
          className="fixed left-1/2 top-1/2 z-50 max-h-[88svh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xs border border-linha bg-fundo text-tinta shadow-[0_28px_80px_-24px_rgba(0,0,0,0.65)] focus:outline-none"
        >
          {/* Filete dourado superior */}
          <span
            aria-hidden="true"
            className="block h-0.5 w-full bg-gradient-to-r from-transparent via-acao to-transparent"
          />

          {seguradora ? (
            <div className="space-y-6 p-6 sm:p-7">
              {/* Cabeçalho com logo real e botão fechar */}
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-center gap-4">
                  <span className="inline-flex h-12 w-28 shrink-0 items-center justify-center rounded-xs border border-linha/40 bg-white px-3 py-2">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={seguradora.logo}
                      alt=""
                      aria-hidden="true"
                      width={96}
                      height={32}
                      className="max-h-7 w-auto object-contain"
                    />
                  </span>
                  <div>
                    <Dialog.Title className="font-display text-2xl font-bold leading-tight text-tinta">
                      {seguradora.nome}
                    </Dialog.Title>
                    <Dialog.Description
                      id="painel-seguradora-desc"
                      className="mt-1 text-sm leading-5 text-tinta-2"
                    >
                      {especialistas.length > 1
                        ? "Atendimento dedicado com dois especialistas na Schmid."
                        : "Fale direto com o especialista responsável na Schmid."}
                    </Dialog.Description>
                  </div>
                </div>

                <Dialog.Close asChild>
                  <button
                    type="button"
                    aria-label="Fechar painel"
                    className="inline-flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-xs border border-linha bg-superficie text-tinta-2 transition-[border-color,color,transform] duration-150 ease-out hover:border-dourado hover:text-tinta active:scale-[0.96]"
                  >
                    <X aria-hidden="true" className="size-5" />
                  </button>
                </Dialog.Close>
              </div>

              {/* Ramos fortes e requisitos: ocultos enquanto validado === false */}
              {mostrarRamos && infoRamos ? (
                <div
                  data-painel-ramos="visivel"
                  className="space-y-5 border-t border-linha pt-5"
                >
                  <div>
                    <h3 className="text-sm font-semibold text-tinta">Ramos fortes</h3>
                    <ul className="mt-2.5 flex flex-wrap gap-2">
                      {infoRamos.ramos.map((ramo) => (
                        <li
                          key={ramo}
                          className="rounded-xs border border-linha bg-superficie px-2.5 py-1 text-xs font-medium text-tinta-2"
                        >
                          {ramo}
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <h3 className="text-sm font-semibold text-tinta">O que separar para cotar</h3>
                    <ul className="mt-2 space-y-1.5 text-sm leading-6 text-tinta-2">
                      {infoRamos.paraCotar.map((item) => (
                        <li key={item} className="flex gap-2.5">
                          <span aria-hidden="true" className="mt-2.5 size-1.5 shrink-0 bg-dourado" />
                          <span>{item}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              ) : null}

              {/* Especialistas responsáveis + WhatsApp */}
              <div className="space-y-3 border-t border-linha pt-5">
                <h3 className="text-sm font-semibold text-tinta">
                  {especialistas.length > 1
                    ? "Especialistas responsáveis"
                    : "Especialista responsável"}
                </h3>

                <ul className="space-y-3">
                  {especialistas.map((pessoa) => {
                    const primeiroNome = pessoa.name.trim().split(/\s+/)[0] ?? pessoa.name;
                    const whatsappHref = linkWhatsappSeguradora(pessoa, seguradora.nomeCurto);

                    return (
                      <li
                        key={pessoa.name}
                        className="flex flex-col gap-4 rounded-xs border border-linha bg-superficie p-4 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div className="flex items-center gap-3.5">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={pessoa.photo.src}
                            alt={`Foto de ${pessoa.name}`}
                            width={56}
                            height={56}
                            className="size-14 shrink-0 rounded-xs object-cover object-top"
                          />
                          <div>
                            <p className="font-semibold text-tinta">{pessoa.name}</p>
                            <p className="text-sm leading-5 text-tinta-2">{pessoa.role}</p>
                          </div>
                        </div>

                        {whatsappHref ? (
                          <Button asChild size="sm" className="w-full shrink-0 sm:w-auto">
                            <a
                              href={whatsappHref}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-whatsapp-especialista={pessoa.name}
                            >
                              <MessageCircle aria-hidden="true" className="size-4" />
                              Falar com {primeiroNome}
                              <ArrowUpRight aria-hidden="true" className="size-4" />
                            </a>
                          </Button>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </div>

              {/* Ações secundárias discretas */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-linha pt-4 text-sm">
                <Link href="/cadastro" className="link" onClick={aoFechar}>
                  Cadastrar corretora nesta seguradora
                </Link>
                <Link
                  href="/seguradoras"
                  className="text-tinta-2 underline-offset-4 hover:text-tinta hover:underline"
                  onClick={aoFechar}
                >
                  Ver diretório completo
                </Link>
              </div>
            </div>
          ) : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
