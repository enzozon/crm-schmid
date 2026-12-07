import { cn } from "@/lib/utils";

export function SectionHeading({ id, title, description, light = false, className }: { id?: string; title: string; description?: string; light?: boolean; className?: string }) {
  return <div className={cn("max-w-2xl", className)}>
    <h2 id={id} className={cn("t-h2", light ? "text-white" : "text-ink")}>{title}</h2>
    {description && <p className={cn("t-lead mt-4", light && "text-on-dark")}>{description}</p>}
  </div>;
}
