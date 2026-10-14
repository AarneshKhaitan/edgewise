import type { ComponentProps } from "react";
import { cn } from "../../lib/utils";

/** shadcn/ui Alert: an announced block (role="alert"), set as a ruled release notice. Used only where
 * something went wrong, so a page never carries more than the one alert it means. */
export function Alert({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      role="alert"
      data-slot="alert"
      className={cn("flex flex-col gap-2 border border-down/60 px-5 py-4 text-ink", className)}
      {...props}
    />
  );
}

export function AlertTitle({ className, ...props }: ComponentProps<"h2">) {
  return <h2 data-slot="alert-title" className={cn("text-down", className)} {...props} />;
}

export function AlertDescription({ className, ...props }: ComponentProps<"p">) {
  return <p data-slot="alert-description" className={cn("text-ink", className)} {...props} />;
}
