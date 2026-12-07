import * as React from "react";
import { cn } from "@/lib/utils";

export const fieldClass = "w-full rounded-xs border border-field bg-white px-4 text-base text-ink outline-none transition-[border-color,box-shadow] placeholder:text-muted focus-visible:border-ink focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] aria-[invalid=true]:border-danger disabled:opacity-50";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn("h-12", fieldClass, className)} {...props} />;
}
