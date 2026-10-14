import type { ComponentProps } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

/** shadcn/ui Badge as a release label: a ruled box of small caps text. Colour always rides with a word. */
const badgeVariants = cva(
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-none border px-1.5 py-px text-[0.75rem] font-semibold leading-5",
  {
    variants: {
      variant: {
        default: "border-rule text-ink",
        live: "border-up/70 text-up",
        demo: "border-demo/70 text-demo",
        caution: "border-[var(--caution-rule)] text-[var(--caution-ink)]",
        muted: "border-rule text-ink-2 font-normal",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export function Badge({ className, variant, ...props }: ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span data-slot="badge" className={cn(badgeVariants({ variant }), className)} {...props} />;
}
