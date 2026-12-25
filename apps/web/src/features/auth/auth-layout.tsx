import type { ReactNode } from "react";

import { Logo } from "@/components/logo";
import { SourcePicture } from "@/components/source-picture";
import { Link } from "@/lib/router";

export function AuthLayout({ title, description, children, footer }: {
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="flex min-h-screen flex-col lg:grid lg:grid-cols-[1fr_1.1fr]">
      <div className="flex flex-col bg-frame px-4 py-4 sm:px-6 lg:px-10 lg:py-8">
        <Link to="/" className="self-start rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white">
          <Logo />
        </Link>
        <div className="my-auto hidden justify-center py-8 lg:flex">
          <SourcePicture />
        </div>
      </div>
      <main className="flex flex-1 flex-col px-4 py-10 sm:px-6 lg:justify-center">
        <div className="mx-auto w-full max-w-sm">
          <h1 className="text-[2rem] font-bold leading-tight tracking-tight">{title}</h1>
          {description && <p className="mt-2 text-[15px] text-muted-foreground">{description}</p>}
          <div className="mt-7">{children}</div>
          {footer && <div className="mt-8 border-t pt-5 text-sm text-muted-foreground">{footer}</div>}
        </div>
      </main>
    </div>
  );
}
