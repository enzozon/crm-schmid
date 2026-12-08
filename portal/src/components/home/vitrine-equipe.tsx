"use client";

import { useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import Image from "next/image";
import Link from "next/link";
import { ArrowUpRight, Mail, MessageCircle, Plus } from "lucide-react";
import { Revelar } from "@/components/fx/revelar";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { commercialTeam, founder, type TeamMember } from "@/data/team";
import { cn } from "@/lib/utils";

const EQUIPE_VITRINE: readonly TeamMember[] = [founder, ...commercialTeam];

/**
 * Monta o link de WhatsApp da vitrine da equipe (sem seguradora na mensagem).
 * Retorna null quando a pessoa não tem WhatsApp público (caso do Thiago Schmid).
 */
export function linkWhatsappEquipe(pessoa: TeamMember): string | null {
  if (!pessoa.whatsappUrl) return null;
  const primeiroNome = pessoa.name.trim().split(/\s+/)[0] ?? pessoa.name;
  const mensagem = `Olá, ${primeiroNome}! Vim pelo site da Schmid e quero conversar sobre parceria.`;
  return `${pessoa.whatsappUrl}?text=${encodeURIComponent(mensagem)}`;
}

function primeiroNomeDe(nomeCompleto: string): string {
  return nomeCompleto.trim().split(/\s+/)[0] ?? nomeCompleto;
}

function CardPessoa({ pessoa, indice }: { pessoa: TeamMember; indice: number }) {
  const { reduzido, ponteiroFino } = usarMovimento();
  const [fixado, setFixado] = useState(false);
  const [emHover, setEmHover] = useState(false);
  const botaoRef = useRef<HTMLButtonElement>(null);
  const painelId = useId();

  const aberto = fixado || emHover;
  const primeiroNome = primeiroNomeDe(pessoa.name);
  const whatsappHref = linkWhatsappEquipe(pessoa);
  const ehFundador = !pessoa.whatsappUrl && (!pessoa.insurers || pessoa.insurers.length === 0);

  function aoEntrarPonteiro(evento: PointerEvent<HTMLElement>) {
    if (ponteiroFino && evento.pointerType === "mouse") {
      setEmHover(true);
    }
  }

  function aoSairPonteiro(evento: PointerEvent<HTMLElement>) {
    if (evento.pointerType === "mouse") {
      setEmHover(false);
    }
  }

  function alternarPorClique() {
    if (fixado) {
      setFixado(false);
      setEmHover(false);
      return;
    }
    setFixado(true);
  }

  function aoTeclar(evento: KeyboardEvent<HTMLElement>) {
    if (evento.key === "Escape" && aberto) {
      evento.preventDefault();
      setFixado(false);
      setEmHover(false);
      botaoRef.current?.focus();
    }
  }

  return (
    <Revelar as="li" atraso={indice * 0.05} className="min-w-0">
      <article
        data-equipe-card={pessoa.name}
        data-estado={aberto ? "aberto" : "fechado"}
        onPointerEnter={aoEntrarPonteiro}
        onPointerLeave={aoSairPonteiro}
        onKeyDown={aoTeclar}
        className={cn(
          "group relative flex aspect-[3/4] min-h-[420px] w-full flex-col justify-end overflow-hidden rounded-xs border bg-[#0A0E17] text-[#F3F5F9]",
          aberto ? "border-[#D4A72C]/70" : "border-linha",
          !reduzido && "transition-[border-color,transform] duration-200 ease-out",
        )}
      >
        {/* Retrato real da equipe */}
        <Image
          src={pessoa.photo.src}
          alt={`${pessoa.name}, ${pessoa.role.toLowerCase()}`}
          fill
          sizes="(min-width: 1024px) 288px, (min-width: 640px) 46vw, calc(100vw - 2.5rem)"
          loading="lazy"
          className={cn(
            "object-cover",
            ehFundador ? "object-top" : "object-[center_22%]",
            !reduzido && "transition-transform duration-500 ease-out",
            !reduzido && ponteiroFino && aberto && "scale-[1.03]",
          )}
        />

        {/* Vinheta editorial para contraste AA sobre a fotografia */}
        <div
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute inset-0",
            !reduzido && "transition-opacity duration-200 ease-out",
            aberto
              ? "bg-gradient-to-t from-[#060911] via-[#0A0E17]/88 to-[#0A0E17]/30"
              : "bg-gradient-to-t from-[#060911]/95 via-[#0A0E17]/45 to-transparent",
          )}
        />

        {/* Filete dourado superior quando ativo */}
        <span
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute inset-x-0 top-0 z-20 h-0.5 bg-gradient-to-r from-transparent via-[#FCC400] to-transparent",
            !reduzido && "transition-opacity duration-200 ease-out",
            aberto ? "opacity-100" : "opacity-0",
          )}
        />

        {/* Controle interativo acessível (não envolve o link de WhatsApp) */}
        <button
          ref={botaoRef}
          type="button"
          aria-expanded={aberto}
          aria-controls={painelId}
          aria-label={
            aberto
              ? `Recolher detalhes de ${pessoa.name}`
              : whatsappHref
                ? `Ver especialidade, seguradoras e WhatsApp de ${pessoa.name}`
                : `Ver atuação de ${pessoa.name}`
          }
          onClick={alternarPorClique}
          className="absolute inset-0 z-10 cursor-pointer bg-transparent focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-[#FCC400]"
        />

        {/* Camada editorial inferior */}
        <div className="pointer-events-none relative z-20 flex flex-col p-5">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h3 className="font-display text-xl font-bold leading-tight text-[#F3F5F9]">
                {pessoa.name}
              </h3>
              <p className="mt-1 text-sm font-medium leading-snug text-[#D4A72C]">
                {pessoa.role}
              </p>
            </div>
            <span
              aria-hidden="true"
              className={cn(
                "grid size-8 shrink-0 place-items-center rounded-xs border text-[#F3F5F9]",
                aberto
                  ? "border-[#FCC400]/60 bg-[#FCC400]/15 text-[#FCC400]"
                  : "border-white/20 bg-[#0A0E17]/65",
                !reduzido && "transition-[transform,border-color,background-color,color] duration-200 ease-out",
              )}
            >
              <Plus className={cn("size-4", aberto && "rotate-45")} />
            </span>
          </div>

          {!aberto ? (
            <p className="mt-3 text-xs font-medium text-[#B8C3D6]">
              {whatsappHref
                ? `${pessoa.insurers?.length ?? 0} seguradoras · toque ou passe o cursor`
                : "Direção · toque ou passe o cursor"}
            </p>
          ) : null}

          {/* Painel de detalhes revelado por hover, toque ou teclado */}
          <div
            id={painelId}
            data-equipe-detalhes={aberto ? "aberto" : "fechado"}
            aria-hidden={!aberto}
            className={cn(
              "grid",
              !reduzido && "transition-[grid-template-rows,opacity] duration-200 ease-out",
              aberto ? "visible mt-4 grid-rows-[1fr] opacity-100" : "invisible grid-rows-[0fr] opacity-0",
            )}
          >
            <div className="overflow-hidden">
              <div className="space-y-4 border-t border-white/15 pt-4">
                {pessoa.insurers && pessoa.insurers.length > 0 ? (
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#B8C3D6]">
                      Seguradoras atendidas
                    </p>
                    <ul
                      aria-label={`Seguradoras atendidas por ${pessoa.name}`}
                      className="mt-2 flex flex-wrap gap-1.5"
                    >
                      {pessoa.insurers.map((seguradora) => (
                        <li
                          key={seguradora}
                          className="rounded-xs border border-white/15 bg-white/10 px-2 py-0.5 text-xs font-medium text-[#F3F5F9]"
                        >
                          {seguradora}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <p className="text-xs leading-relaxed text-[#D8DFEC]">
                    {pessoa.bio}
                  </p>
                )}

                {whatsappHref || pessoa.email ? (
                  <div className="space-y-2 pt-0.5">
                    {whatsappHref ? (
                      <a
                        href={whatsappHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        tabIndex={aberto ? 0 : -1}
                        data-whatsapp-equipe={pessoa.name}
                        className={cn(
                          "pointer-events-auto inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xs bg-[#FCC400] px-4 py-2.5 text-sm font-semibold text-[#0A0E17] hover:bg-[#FFD43D] active:scale-[0.98] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
                          !reduzido && "transition-[background-color,transform] duration-150 ease-out",
                        )}
                      >
                        <MessageCircle aria-hidden="true" className="size-4 shrink-0" />
                        <span>Falar com {primeiroNome}</span>
                        <ArrowUpRight aria-hidden="true" className="size-4 shrink-0" />
                        <span className="sr-only"> no WhatsApp (abre em nova aba)</span>
                      </a>
                    ) : null}
                    {pessoa.email ? (
                      <a
                        href={`mailto:${pessoa.email}`}
                        tabIndex={aberto ? 0 : -1}
                        className="pointer-events-auto inline-flex min-h-9 w-full items-center justify-center gap-1.5 break-all text-xs font-medium text-[#D8DFEC] underline decoration-white/30 underline-offset-4 transition-colors hover:text-white hover:decoration-[#FCC400] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#FCC400]"
                      >
                        <Mail aria-hidden="true" className="size-3.5 shrink-0 text-[#D4A72C]" />
                        <span>{pessoa.email}</span>
                      </a>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      </article>
    </Revelar>
  );
}

export function VitrineEquipe() {
  return (
    <section
      aria-labelledby="equipe"
      className="section border-b border-linha bg-fundo text-tinta"
    >
      <div className="wrap">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <h2 id="equipe" className="t-h2 text-tinta">
              Fale com seu especialista
            </h2>
            <p className="t-body mt-3 max-w-[54ch]">
              Cada pessoa da equipe cuida de seguradoras específicas. Passe o cursor ou toque em um
              retrato para ver a carteira e chamar direto no WhatsApp.
            </p>
          </div>
          <Link href="/sobre#equipe" className="link inline-flex min-h-11 shrink-0 items-center">
            Ver o que cada um faz
          </Link>
        </div>

        <ul className="mt-10 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:mt-12 lg:grid-cols-4 lg:gap-6">
          {EQUIPE_VITRINE.map((pessoa, indice) => (
            <CardPessoa key={pessoa.name} pessoa={pessoa} indice={indice} />
          ))}
        </ul>
      </div>
    </section>
  );
}
