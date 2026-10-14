import type { ComponentProps } from "react";
import { cn } from "../../lib/utils";

/** shadcn/ui Input, square and ruled. Focus is the release's one accent. */
export function Input({ className, type, ...props }: ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-9 w-full min-w-0 rounded-none border border-rule bg-surface px-2.5 text-sm font-normal text-ink",
        "placeholder:text-ink-2 hover:border-ink-2 disabled:opacity-60",
        "[color-scheme:inherit]",
        className,
      )}
      {...props}
    />
  );
}
