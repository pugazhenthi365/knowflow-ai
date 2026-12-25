import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex items-center gap-1.5 whitespace-nowrap text-[13px] font-medium [&_svg]:size-3.5", {
  variants: {
    variant: {
      default: "rounded-full bg-mark px-2 py-0.5 text-xs font-bold text-foreground",
      success: "text-success",
      destructive: "text-destructive",
      outline: "text-muted-foreground",
      /** A quiet label beside a heading. */
      label: "rounded bg-accent px-2 py-0.5 text-accent-foreground",
    },
  },
  defaultVariants: { variant: "default" },
});

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
