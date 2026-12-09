import { Plus } from "lucide-react";

export function Faq({ items }: { items: readonly { question: string; answer: string }[] }) {
  return <div className="border-t border-line">
    {items.map(item => <details key={item.question} className="group border-b border-line">
      <summary className="flex min-h-16 cursor-pointer items-center justify-between gap-6 py-4 text-lg font-semibold text-ink">
        {item.question}
        <Plus aria-hidden="true" className="size-5 shrink-0 text-ink transition-transform duration-200 ease-out group-open:rotate-45" />
      </summary>
      <p className="t-body max-w-[68ch] pb-6">{item.answer}</p>
    </details>)}
  </div>;
}
