import { LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-[1.75rem] font-bold leading-tight tracking-tight break-words sm:text-[2rem]">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-[15px] text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-3 sm:pt-1">{actions}</div>}
    </div>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
      <LoaderCircle className="size-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
      {label}
    </p>
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl bg-muted px-6 py-10 sm:px-10 sm:py-12">
      <span className="text-primary [&_svg]:size-7" aria-hidden="true">
        {icon}
      </span>
      <h2 className="mt-3 text-xl font-bold tracking-tight">{title}</h2>
      <div className="mt-1.5 flex max-w-xl flex-col items-start gap-4 text-[15px] text-muted-foreground">{children}</div>
    </div>
  );
}
