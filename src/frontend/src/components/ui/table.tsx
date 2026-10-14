import type { ComponentProps } from "react";
import { cn } from "../../lib/utils";

/** shadcn/ui Table as a release table: an ink rule under the header, hairlines between rows, no box. */
export function Table({ className, ...props }: ComponentProps<"table">) {
  return (
    <table
      data-slot="table"
      className={cn(
        "w-full border-collapse text-sm tabular-nums",
        "[&_thead_th]:border-b [&_thead_th]:border-ink [&_thead_th]:px-3 [&_thead_th]:pb-2 [&_thead_th]:pt-1",
        "[&_thead_th]:text-left [&_thead_th]:align-bottom [&_thead_th]:text-[0.8125rem] [&_thead_th]:font-semibold [&_thead_th]:text-ink-2",
        "[&_tbody_td]:border-b [&_tbody_td]:border-rule [&_tbody_td]:px-3 [&_tbody_td]:py-2.5 [&_tbody_td]:align-top",
        "[&_tbody_th]:border-b [&_tbody_th]:border-rule [&_tbody_th]:px-3 [&_tbody_th]:py-2.5 [&_tbody_th]:text-left [&_tbody_th]:align-top [&_tbody_th]:font-semibold",
        "[&_tbody_tr:hover_td]:bg-surface [&_tbody_tr:hover_th]:bg-surface",
        className,
      )}
      {...props}
    />
  );
}
