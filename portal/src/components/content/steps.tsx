import { partnershipSteps } from "@/data/partnership";

// A ordem importa aqui: os números contam a sequência do cadastro.
export function Steps() {
  return <ol className="grid gap-px overflow-hidden border border-line bg-line md:grid-cols-3">
    {partnershipSteps.map((step, index) => <li key={step.title} className="bg-white p-7 sm:p-9">
      <span aria-hidden="true" className="font-display grid size-11 place-items-center rounded-xs bg-brand text-lg font-bold text-ink">{index + 1}</span>
      <h3 className="t-h3 mt-6">{step.title}</h3>
      <p className="t-body mt-3">{step.description}</p>
    </li>)}
  </ol>;
}
