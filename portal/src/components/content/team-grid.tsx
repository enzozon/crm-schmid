import Image from "next/image";
import { Mail, MessageCircle } from "lucide-react";
import { commercialTeam, founder } from "@/data/team";

// Equipe com foto real, seguradoras e contato direto dos especialistas. Com bios: versão completa de /sobre.
export function TeamGrid({ withBios = false, includeFounder = true }: { withBios?: boolean; includeFounder?: boolean }) {
  const people = includeFounder ? [founder, ...commercialTeam] : commercialTeam;
  return <ul className={includeFounder ? "grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-4" : "grid gap-x-6 gap-y-12 sm:grid-cols-2 lg:grid-cols-3"}>
    {people.map(person => <li key={person.name} className="flex flex-col">
      <div className="photo-frame relative aspect-[4/5]">
        <Image src={person.photo.src} alt={`${person.name}, ${person.role.toLowerCase()}`} fill sizes="(min-width: 1024px) 290px, (min-width: 640px) 45vw, calc(100vw - 2.5rem)" className="object-cover object-[center_30%]" loading="lazy" />
      </div>
      <h3 className="t-h3 mt-5">{person.name}</h3>
      <p className="mt-1 text-[0.9375rem] font-medium text-brand-ink">{person.role}</p>
      {withBios && <p className="t-body mt-3">{person.bio}</p>}
      {person.insurers && person.insurers.length > 0 && <div className="mt-4">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Seguradoras</p>
        <ul aria-label={`Seguradoras atendidas por ${person.name}`} className="mt-2 flex flex-wrap gap-1.5">
          {person.insurers.map(insurer => <li key={insurer} className="rounded-xs border border-linha bg-fundo px-2 py-0.5 text-xs font-medium text-tinta-2">{insurer}</li>)}
        </ul>
      </div>}
      {(person.whatsappUrl || person.email) && <div className="mt-4 space-y-1 border-t border-line pt-3">
        {person.whatsappUrl && person.phone && <div>
          <a href={person.whatsappUrl} target="_blank" rel="noopener noreferrer" className="link inline-flex min-h-10 items-center gap-2 text-sm">
            <MessageCircle aria-hidden="true" className="size-4 shrink-0" />
            <span>{person.phone}</span>
            <span className="sr-only"> — WhatsApp de {person.name} (abre em nova aba)</span>
          </a>
        </div>}
        {person.email && <div>
          <a href={`mailto:${person.email}`} className="link inline-flex min-h-10 items-center gap-2 break-all text-sm">
            <Mail aria-hidden="true" className="size-4 shrink-0" />
            <span>{person.email}</span>
          </a>
        </div>}
      </div>}
    </li>)}
  </ul>;
}
