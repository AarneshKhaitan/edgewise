import type { ComponentProps } from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

/** shadcn/ui Button, set in the release's vocabulary: square, ruled, ink on ground. */
const buttonVariants = cva(
  "inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-none border font-semibold " +
    "transition-colors duration-150 disabled:cursor-progress disabled:opacity-60",
  {
    variants: {
      variant: {
        default: "border-ink bg-ink text-ground hover:bg-ink-2 hover:border-ink-2",
        outline: "border-rule bg-transparent text-ink hover:border-ink",
        ghost: "border-transparent bg-transparent text-ink underline decoration-rule underline-offset-4 hover:decoration-ink",
      },
      size: {
        default: "h-9 px-4 text-sm",
        sm: "h-8 px-3 text-[0.8125rem]",
        wide: "h-10 min-w-56 self-center px-6 text-sm",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return <Comp data-slot="button" className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
