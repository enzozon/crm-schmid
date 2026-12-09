import * as React from "react";
import { cn } from "@/lib/utils";

export const fieldClass = "w-full rounded-xs border border-field bg-fundo px-4 text-base text-tinta outline-none transition-[border-color,box-shadow] placeholder:text-tinta-suave focus-visible:border-tinta focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] aria-[invalid=true]:border-danger disabled:opacity-50";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn("h-12", fieldClass, className)} {...props} />;
}
