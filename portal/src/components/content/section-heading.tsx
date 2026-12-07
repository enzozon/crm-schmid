import { cn } from "@/lib/utils";

export function SectionHeading({ eyebrow, title, description, light = false, className }: { eyebrow: string; title: string; description?: string; light?: boolean; className?: string }) {
  return <div className={cn("max-w-2xl", className)}><p className="eyebrow">{eyebrow}</p><h2 className={cn("mt-4 text-3xl font-semibold leading-[1.16] tracking-[-0.045em] sm:text-4xl lg:text-[2.7rem]", light ? "text-white" : "text-[#242932]")}>{title}</h2>{description && <p className={cn("mt-5 text-base leading-8", light ? "text-[#bac1cb]" : "text-[#65707d]")}>{description}</p>}</div>;
}
