import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-xs font-semibold transition-[background-color,color,border-color,transform,box-shadow] duration-200 ease-out active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-acao text-acao-tinta shadow-[0_1px_0_rgba(10,14,23,.22)] hover:bg-acao-hover hover:shadow-[0_6px_16px_-6px_rgba(10,14,23,.4)]",
        dark: "bg-[#0A0E17] text-[#F3F5F9] hover:bg-[#182135]",
        outline: "border border-tinta/75 bg-transparent text-tinta hover:bg-tinta hover:text-fundo",
        "outline-light": "border border-white/70 bg-transparent text-white hover:bg-white hover:text-[#0A0E17]",
        ghost: "text-tinta hover:bg-superficie",
      },
      size: { default: "min-h-12 px-6 text-[0.9375rem]", sm: "min-h-10 px-4 text-sm", lg: "min-h-14 px-7 text-base", icon: "size-11" },
    },
    defaultVariants: { variant: "primary", size: "default" },
  },
);

export function Button({ className, variant, size, asChild = false, ...props }: React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return <Comp data-slot="button" className={cn(buttonVariants({ variant, size, className }))} {...props} />;
}
