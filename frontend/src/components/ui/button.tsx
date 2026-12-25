import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/utils/cn";
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-full px-5 py-3 font-semibold transition disabled:opacity-50",
  {
    variants: {
      variant: {
        default: "bg-[#c7430b] text-white hover:bg-[#a33708]",
        outline: "border border-stone-300 bg-white hover:bg-orange-50",
        secondary: "bg-stone-900 text-white hover:bg-stone-700",
      },
    },
    defaultVariants: { variant: "default" },
  },
);
export function Button({
  className,
  variant,
  asChild,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp className={cn(buttonVariants({ variant }), className)} {...props} />
  );
}
