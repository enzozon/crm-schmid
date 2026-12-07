"use client";

import * as React from "react";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export function Checkbox({ className, ...props }: React.ComponentProps<typeof CheckboxPrimitive.Root>) {
  return <CheckboxPrimitive.Root className={cn("peer size-5 shrink-0 rounded-sm border border-[#9aa0a8] bg-white data-[state=checked]:border-[#242932] data-[state=checked]:bg-[#242932] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]", className)} {...props}><CheckboxPrimitive.Indicator className="flex items-center justify-center text-white"><Check className="size-3.5" /></CheckboxPrimitive.Indicator></CheckboxPrimitive.Root>;
}
