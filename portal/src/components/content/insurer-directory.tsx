"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import Image from "next/image";
import Link from "next/link";
import { ArrowUpRight, ChevronRight, Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { coverageFilters, insurerGuides, type CoverageFilter, type InsurerGuide } from "@/data/insurer-guides";
import { insurerProfiles, type InsurerLink } from "@/data/insurers";
import { partnerLogos } from "@/data/partners";
import { cn } from "@/lib/utils";

type Profile = (typeof insurerProfiles)[number];
const detailTabs = [
  { value: "coverage", label: "Ramos e exemplos" },
  { value: "quote", label: "Para pedir cotação" },
] as const;
type DetailTab = (typeof detailTabs)[number]["value"];

function searchable(text: string) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function guideFor(profile: Profile): InsurerGuide {
  return insurerGuides[profile.brand];
}

export function InsurerDirectory() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [activeTab, setActiveTab] = useState<DetailTab>("coverage");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<CoverageFilter>("all");
  const [destination, setDestination] = useState<InsurerLink | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const confirmation = useRef<HTMLDialogElement>(null);
  const cancelConfirmation = useRef<HTMLButtonElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const tabButtons = useRef<Partial<Record<DetailTab, HTMLButtonElement | null>>>({});
  const id = useId();
  const searchTerms = searchable(query).split(/\s+/).filter(Boolean);
  const visible = insurerProfiles.filter(item => {
    const match = searchable([item.name, ...item.lines.map(line => line.name)].join(" "));
    return (filter === "all" || guideFor(item).categories.includes(filter)) &&
      searchTerms.every(term => match.includes(term));
  });
  const guide = profile ? guideFor(profile) : null;

  useEffect(() => {
    if (!profile || !dialog.current || dialog.current.open) return;
    dialog.current.showModal();
    close.current?.focus();
  }, [profile]);

  useEffect(() => {
    if (!destination || !confirmation.current || confirmation.current.open) return;
    confirmation.current.showModal();
    cancelConfirmation.current?.focus();
  }, [destination]);

  function openProfile(event: MouseEvent<HTMLButtonElement>, next: Profile) {
    trigger.current = event.currentTarget;
    setActiveTab("coverage");
    setProfile(next);
  }

  function moveTab(event: KeyboardEvent<HTMLButtonElement>) {
    let next: DetailTab;
    if (event.key === "Home") next = "coverage";
    else if (event.key === "End") next = "quote";
    else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      next = activeTab === "coverage" ? "quote" : "coverage";
    } else return;
    event.preventDefault();
    setActiveTab(next);
    tabButtons.current[next]?.focus();
  }

  return <>
    <div className="mb-6 grid gap-4 border-b border-[#e4e6e9] pb-5">
      <label className="grid max-w-md gap-2 text-sm font-semibold text-[#242932]" htmlFor={id + "-search"}>
        Buscar por seguradora ou ramo
        <span className="relative">
          <Search className="pointer-events-none absolute left-4 top-3.5 size-5 text-[#805e18]" aria-hidden="true" />
          <Input id={id + "-search"} type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Ex.: Zurich, frota ou garantia" className="pl-11" />
        </span>
      </label>
      <div role="group" aria-label="Filtrar por tipo de seguro" className="flex flex-wrap gap-2">
        {coverageFilters.map(option => <button key={option.value} type="button" aria-pressed={filter === option.value}
          onClick={() => setFilter(option.value)}
          className={cn("min-h-10 cursor-pointer rounded-sm border px-3 py-2 text-sm font-semibold outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[#ab8024] focus-visible:ring-offset-2",
            filter === option.value ? "border-[#242932] bg-[#242932] text-white" : "border-[#e1e3e6] bg-white text-[#39414d] hover:border-[#ab8024] hover:bg-[#fcfaf4]")}>
          {option.label}
        </button>)}
      </div>
      <p className="text-sm text-[#596572]" role="status">{visible.length} {visible.length === 1 ? "empresa encontrada" : "empresas encontradas"}</p>
    </div>
    {!visible.length && <div className="border border-[#e4e6e9] bg-white p-6">
      <p className="font-semibold">Nenhuma empresa corresponde à busca.</p>
      <Button className="mt-3" variant="outline" size="sm" onClick={() => { setQuery(""); setFilter("all"); }}>Limpar filtros</Button>
    </div>}
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 lg:grid-cols-4">
      {visible.map(item => <li key={item.brand} className="min-w-0">
        <button
          type="button"
          aria-haspopup="dialog"
          aria-controls={id}
          onClick={event => openProfile(event, item)}
          className="group flex h-full min-h-40 w-full cursor-pointer flex-col items-center justify-between gap-3 border border-[#e4e6e9] bg-white p-3 text-center outline-none transition-colors hover:border-[#d8af45] hover:bg-[#fcfaf4] focus-visible:ring-2 focus-visible:ring-[#ab8024] focus-visible:ring-offset-2 sm:p-4"
        >
          <Image src={partnerLogos[item.brand]} alt="" width={156} height={56} sizes="132px" className="h-14 w-full max-w-[132px] object-contain" />
          <span className="text-sm font-bold text-[#242932] sm:text-base">{item.name}</span>
          <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#805e18]">
            Ver ramos <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
          </span>
        </button>
      </li>)}
    </ul>

    <dialog
      ref={dialog}
      id={id}
      aria-labelledby={profile ? id + "-name" : undefined}
      aria-describedby={profile ? id + "-description" : undefined}
      onClick={event => { if (event.target === event.currentTarget) dialog.current?.close(); }}
      onClose={() => { setProfile(null); trigger.current?.focus(); }}
      className="m-auto max-h-[calc(100dvh_-_2rem)] w-[calc(100%_-_2rem)] max-w-2xl overflow-y-auto border border-[#e3e5e8] bg-white p-0 text-[#242932] shadow-2xl backdrop:bg-[#19212c]/65 sm:max-h-[calc(100dvh_-_4rem)]"
    >
      {profile && <div className="border-t-4 border-[#d8af45] p-5 sm:p-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <Image src={partnerLogos[profile.brand]} alt="" width={168} height={56} sizes="144px" className="h-14 w-36 object-contain object-left" />
            <h2 id={id + "-name"} className="mt-4 text-2xl font-bold tracking-tight sm:text-3xl">{profile.name}</h2>
          </div>
          <Button ref={close} type="button" size="icon" variant="outline" aria-label="Fechar detalhes" onClick={() => dialog.current?.close()}>
            <X className="size-5" aria-hidden="true" />
          </Button>
        </div>
        <p id={id + "-description"} className="mt-4 text-sm leading-7 text-[#525c68] sm:text-base">{profile.description}</p>
        {guide && <>
          <div role="tablist" aria-label="Detalhes da seguradora" className="mt-6 grid grid-cols-2 gap-2 border-b border-[#e6e8eb]">
            {detailTabs.map(tab => <button key={tab.value} type="button" role="tab" id={id + "-tab-" + tab.value}
              ref={element => { tabButtons.current[tab.value] = element; }}
              aria-selected={activeTab === tab.value} aria-controls={id + "-panel-" + tab.value}
              tabIndex={activeTab === tab.value ? 0 : -1} onClick={() => setActiveTab(tab.value)} onKeyDown={moveTab}
              className={cn("min-h-11 cursor-pointer border-b-2 px-2 py-2 text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#ab8024]",
                activeTab === tab.value ? "border-[#ab8024] bg-[#fbf7eb] text-[#242932]" : "border-transparent text-[#596572] hover:bg-[#f4f5f6]")}>
              {tab.label}
            </button>)}
          </div>
          <section role="tabpanel" id={id + "-panel-coverage"} aria-labelledby={id + "-tab-coverage"} hidden={activeTab !== "coverage"} tabIndex={0} className="pt-5">
            <h3 className="font-bold">Ramos e produtos</h3>
            {guide.vehicleNote && <p className="mt-3 border-l-2 border-[#d8af45] bg-[#fbf7eb] px-4 py-3 text-sm leading-6 text-[#525c68]">{guide.vehicleNote}</p>}
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {profile.lines.map(line => <li key={line.name} className="bg-[#f4f5f6] px-3 py-2 text-sm leading-6">
                <h4 className="font-semibold">{line.name}</h4>
                {line.links.length ? <ul className="mt-1">
                  {line.links.map(link => <li key={link.url}>
                    <button type="button" aria-haspopup="dialog" onClick={() => setDestination(link)}
                      className="inline-flex min-h-9 cursor-pointer items-center gap-1 text-left font-semibold text-[#805e18] underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-[#ab8024]">
                      {link.label} <ArrowUpRight className="size-4 shrink-0" aria-hidden="true" />
                    </button>
                  </li>)}
                </ul> : <p className="mt-1 text-xs text-[#596572]">Consulte este ramo com a Schmid.</p>}
              </li>)}
            </ul>
            <div className="mt-5 border-l-2 border-[#d8af45] bg-[#fbf7eb] px-4 py-3">
              <h3 className="font-bold">{guide.example.title}</h3>
              <p className="mt-1 text-sm leading-6 text-[#525c68]">{guide.example.text}</p>
            </div>
          </section>
          <section role="tabpanel" id={id + "-panel-quote"} aria-labelledby={id + "-tab-quote"} hidden={activeTab !== "quote"} tabIndex={0} className="pt-5">
            <h3 className="font-bold">O que vale preparar</h3>
            <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6 text-[#525c68] marker:text-[#ac8128]">
              {guide.preparation.map(item => <li key={item}>{item}</li>)}
            </ul>
            <p className="mt-4 text-sm leading-6 text-[#525c68]">A lista ajuda a orientar a primeira conversa. A Schmid informa os documentos necessários para o ramo escolhido.</p>
          </section>
          <div className="mt-6 grid gap-3 border-t border-[#e6e8eb] pt-4">
            <p className="text-xs leading-5 text-[#596572]">Os exemplos dependem do plano. Coberturas, franquias e aceitação devem ser confirmadas na proposta e nas condições do seguro.</p>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
              <Button asChild>
                <Link href={"/contato?perfil=cliente&seguradora=" + profile.brand} onClick={() => dialog.current?.close()}>
                  Falar com a Schmid <ArrowUpRight className="size-4" aria-hidden="true" />
                </Link>
              </Button>
              <button type="button" aria-haspopup="dialog" onClick={() => setDestination(guide.source)}
                className="inline-flex cursor-pointer items-center gap-1 text-sm font-semibold text-[#805e18] underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-[#ab8024]">
                Ver fonte oficial <ArrowUpRight className="size-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        </>}
      </div>}
    </dialog>
    <dialog
      ref={confirmation}
      aria-labelledby={id + "-external-title"}
      aria-describedby={id + "-external-description"}
      onClose={() => setDestination(null)}
      className="m-auto w-[calc(100%_-_2rem)] max-w-md border border-[#e3e5e8] bg-white p-0 text-[#242932] shadow-2xl backdrop:bg-[#19212c]/65"
    >
      {destination && profile && <div className="border-t-4 border-[#d8af45] p-5 sm:p-7">
        <h2 id={id + "-external-title"} className="text-xl font-bold">Abrir site externo?</h2>
        <p id={id + "-external-description"} className="mt-3 text-sm leading-6 text-[#525c68]">
          Você vai abrir <strong>{destination.label}</strong> de <strong>{profile.name}</strong> em uma nova aba.
          <span className="block break-all">{new URL(destination.url).hostname}</span>
        </p>
        <div className="mt-5 flex flex-wrap gap-3">
          <Button ref={cancelConfirmation} variant="outline" type="button" onClick={() => confirmation.current?.close()}>
            Voltar
          </Button>
          <Button asChild>
            <a href={destination.url} target="_blank" rel="noopener noreferrer" onClick={() => confirmation.current?.close()}>
              Abrir site <ArrowUpRight className="size-4" aria-hidden="true" />
            </a>
          </Button>
        </div>
      </div>}
    </dialog>
  </>;
}
