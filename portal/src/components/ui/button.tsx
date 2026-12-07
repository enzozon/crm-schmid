import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva("inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-sm text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45] focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50", {
  variants: {
    variant: {
      primary: "bg-[#D8AF45] text-[#242932] hover:bg-[#e5be59]",
      dark: "bg-[#242932] text-white hover:bg-[#38404d]",
      outline: "border border-current bg-transparent hover:bg-white/10",
      ghost: "hover:bg-[#F1F2F4]",
    },
    size: { default: "h-12 px-6", sm: "h-10 px-4", lg: "h-14 px-7 text-base", icon: "size-10" },
  },
  defaultVariants: { variant: "primary", size: "default" },
});

export function Button({ className, variant, size, asChild = false, ...props }: React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return <Comp data-slot="button" className={cn(buttonVariants({ variant, size, className }))} {...props} />;
}
