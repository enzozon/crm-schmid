import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-xs font-semibold transition-[background-color,color,border-color,transform,box-shadow] duration-200 ease-out active:translate-y-px disabled:pointer-events-none disabled:opacity-50 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-brand text-ink shadow-[0_1px_0_rgba(30,36,48,.18)] hover:bg-brand-hover hover:shadow-[0_6px_16px_-6px_rgba(30,36,48,.35)]",
        dark: "bg-ink text-white hover:bg-ink-2",
        outline: "border border-ink/80 bg-transparent text-ink hover:bg-ink hover:text-white",
        "outline-light": "border border-white/70 bg-transparent text-white hover:bg-white hover:text-ink",
        ghost: "text-ink hover:bg-mist",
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
