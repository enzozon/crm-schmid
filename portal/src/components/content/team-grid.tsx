import Image from "next/image";
import { commercialTeam, founder } from "@/data/team";

// Equipe com foto real. Com bios: versão completa de /sobre.
export function TeamGrid({ withBios = false, includeFounder = true }: { withBios?: boolean; includeFounder?: boolean }) {
  const people = includeFounder ? [founder, ...commercialTeam] : commercialTeam;
  return <ul className={includeFounder ? "grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-4" : "grid gap-x-6 gap-y-12 sm:grid-cols-2 lg:grid-cols-3"}>
    {people.map(person => <li key={person.name}>
      <div className="photo-frame relative aspect-[4/5]">
        <Image src={person.photo.src} alt={`${person.name}, ${person.role.toLowerCase()}`} fill sizes="(min-width: 1024px) 290px, (min-width: 640px) 45vw, calc(100vw - 2.5rem)" className="object-cover object-[center_30%]" loading="lazy" />
      </div>
      <h3 className="t-h3 mt-5">{person.name}</h3>
      <p className="mt-1 text-[0.9375rem] font-medium text-brand-ink">{person.role}</p>
      {withBios && <p className="t-body mt-3">{person.bio}</p>}
    </li>)}
  </ul>;
}
