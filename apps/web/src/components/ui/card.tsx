import type * as React from "react";

import { cn } from "@/lib/utils";

interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  /** `split` is a ruled page section: heading on the left, content on the right on wide screens. */
  layout?: "box" | "split";
}

export function Card({ className, layout = "box", ...props }: CardProps) {
  return (
    <div
      data-layout={layout}
      className={cn(
        "group/card text-card-foreground",
        layout === "box" ? "rounded-xl border bg-card" : "grid gap-x-10 gap-y-5 border-t pt-6 lg:grid-cols-[14rem_minmax(0,1fr)]",
        className,
      )}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col gap-1.5 p-5 group-data-[layout=split]/card:p-0 sm:p-6", className)} {...props} />;
}

export function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h2 className={cn("text-lg font-bold leading-tight tracking-tight", className)} {...props} />;
}

export function CardDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-sm leading-relaxed text-muted-foreground", className)} {...props} />;
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("min-w-0 p-5 pt-0 group-data-[layout=split]/card:p-0 sm:p-6 sm:pt-0", className)} {...props} />;
}
