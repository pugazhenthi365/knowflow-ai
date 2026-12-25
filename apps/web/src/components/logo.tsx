import { cn } from "@/lib/utils";

/** Lines of a document with one of them highlighted. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8 shrink-0", className)} aria-hidden="true">
      <rect width="32" height="32" rx="7" className="fill-white" />
      <path d="M8 9.5h11M8 23h8" className="stroke-frame" strokeWidth="2.5" strokeLinecap="round" />
      <rect x="6" y="13" width="20" height="6.5" rx="1.5" className="fill-mark" />
    </svg>
  );
}

/** Logo and name, for use on the green frame. */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("flex items-center gap-2.5 font-display text-lg font-bold tracking-tight text-frame-foreground", className)}>
      <LogoMark />
      KnowFlow AI
    </span>
  );
}
