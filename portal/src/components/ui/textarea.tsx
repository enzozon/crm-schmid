import * as React from "react";
import { cn } from "@/lib/utils";

export function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return <textarea className={cn("min-h-32 w-full rounded-sm border border-[#d9dce0] bg-white px-4 py-3 text-sm text-[#242932] outline-none placeholder:text-[#808792] focus-visible:border-[#b68c29] focus-visible:ring-2 focus-visible:ring-[#D8AF45]/25 disabled:opacity-50", className)} {...props} />;
}
