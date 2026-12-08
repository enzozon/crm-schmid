"use client";

import * as React from "react";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export function Checkbox({ className, ...props }: React.ComponentProps<typeof CheckboxPrimitive.Root>) {
  return <CheckboxPrimitive.Root className={cn("peer size-5 shrink-0 mt-0.5 rounded-xs border border-field bg-fundo data-[state=checked]:border-tinta data-[state=checked]:bg-tinta", className)} {...props}><CheckboxPrimitive.Indicator className="flex items-center justify-center text-fundo"><Check className="size-3.5" /></CheckboxPrimitive.Indicator></CheckboxPrimitive.Root>;
}
