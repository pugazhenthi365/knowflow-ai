import { Check, FileText } from "lucide-react";
import type { ReactNode } from "react";

import { Logo } from "@/components/logo";
import { SourcePicture } from "@/components/source-picture";
import { Button } from "@/components/ui/button";
import { Link } from "@/lib/router";

const FILES = ["employee-handbook.md", "pickpal-user-guide.pdf", "security-policy.docx"];

const STEPS: { title: string; text: string; picture: ReactNode }[] = [
  {
    title: "Upload",
    text: "Add PDF, Word, text or Markdown files to a collection. They are read and indexed in the background.",
    picture: (
      <ul className="w-full divide-y text-sm">
        {FILES.map((name) => (
          <li key={name} className="flex items-center gap-2.5 py-2.5">
            <FileText className="size-4 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate font-medium">{name}</span>
            <Check className="size-4 shrink-0 text-success" />
          </li>
        ))}
      </ul>
    ),
  },
  {
    title: "Ask",
    text: "Write a question the way you would ask a colleague. Search combines meaning and exact words.",
    picture: (
      <p className="w-full rounded-lg border-2 border-primary bg-white p-4 text-[15px] font-medium leading-snug">
        How quickly must a lost laptop be reported?
        <span className="ml-0.5 inline-block h-[1.1em] w-0.5 translate-y-0.5 bg-primary" />
      </p>
    ),
  },
  {
    title: "Check",
    text: "Every answer cites the document and page it came from. One click opens the exact passage.",
    picture: (
      <p className="text-[15px] leading-loose">
        <span className="marker font-medium">A lost laptop or phone must be reported to the security team within 2 hours.</span>{" "}
        <span className="text-muted-foreground">Laptops are encrypted and lock automatically after 5 minutes.</span>
      </p>
    ),
  },
];

function SameQuestion({ who, access, children }: { who: string; access: string; children: ReactNode }) {
  return (
    <div className="flex flex-col rounded-xl bg-white p-5 sm:p-6">
      <p className="text-sm">
        <span className="font-semibold">{who}</span> <span className="text-muted-foreground">{access}</span>
      </p>
      <p className="mt-4 font-display text-lg font-bold leading-snug">How many days of annual leave do we get?</p>
      <div className="mt-2 text-[15px] leading-relaxed">{children}</div>
    </div>
  );
}

export function LandingPage() {
  return (
    <div className="min-h-screen">
      <div className="bg-frame text-frame-foreground">
        <header className="mx-auto flex h-20 max-w-[76rem] items-center justify-between gap-3 px-4 sm:px-6">
          <Logo />
          <nav aria-label="Account" className="flex items-center gap-1 sm:gap-3">
            <Button asChild variant="ghost" className="px-3 text-white hover:bg-frame-raised hover:text-white focus-visible:ring-white focus-visible:ring-offset-frame">
              <Link to="/login">Sign in</Link>
            </Button>
            <Button asChild variant="mark" className="max-sm:hidden">
              <Link to="/register">Create account</Link>
            </Button>
          </nav>
        </header>
        <div className="mx-auto grid max-w-[76rem] items-center gap-12 px-4 pb-16 pt-8 sm:px-6 lg:grid-cols-[1.05fr_1fr] lg:pb-20 lg:pt-10">
          <div>
            <h1 className="text-[2.5rem] font-bold leading-[1.05] tracking-tight text-balance sm:text-[3.25rem]">
              Answers from your company&apos;s documents, with the source next to them
            </h1>
            <p className="mt-6 max-w-lg text-lg leading-relaxed text-frame-muted">
              KnowFlow AI turns policies, guides and handbooks into a private assistant for your team. It answers only from
              documents each person is allowed to read.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button asChild variant="mark" size="lg">
                <Link to="/register">Get started</Link>
              </Button>
              <Button asChild size="lg" className="border border-white/40 bg-transparent hover:bg-frame-raised focus-visible:ring-white focus-visible:ring-offset-frame">
                <Link to="/login?next=%2Fworkspaces%2Fnew">Open the demo workspace</Link>
              </Button>
            </div>
            <p className="mt-4 text-sm text-frame-muted">The demo needs a free account, so your questions stay private to you.</p>
          </div>
          <SourcePicture className="lg:justify-self-end" />
        </div>
      </div>
      <main>
        <section aria-labelledby="how" className="mx-auto max-w-[76rem] px-4 py-16 sm:px-6 lg:py-20">
          <h2 id="how" className="text-3xl font-bold tracking-tight">How it works</h2>
          <ol className="mt-8 grid gap-x-8 gap-y-10 md:grid-cols-3">
            {STEPS.map((s) => (
              <li key={s.title}>
                <div className="flex h-44 items-center rounded-xl bg-muted px-5" aria-hidden="true">
                  {s.picture}
                </div>
                <h3 className="mt-5 text-xl font-bold tracking-tight">{s.title}</h3>
                <p className="mt-1.5 text-[15px] leading-relaxed text-muted-foreground">{s.text}</p>
              </li>
            ))}
          </ol>
        </section>
        <section aria-labelledby="why" className="bg-signal">
          <div className="mx-auto grid max-w-[76rem] gap-x-14 gap-y-10 px-4 py-16 sm:px-6 lg:grid-cols-[1fr_1.35fr] lg:py-20">
            <div>
              <h2 id="why" className="text-3xl font-bold leading-tight tracking-tight text-balance">Permissions are checked before the AI sees anything</h2>
              <p className="mt-4 text-base leading-relaxed">
                Two people can ask the same question and get different answers. Documents a person cannot open are never sent to
                the AI service on their behalf.
              </p>
              <p className="mt-4 text-base leading-relaxed">
                If the documents do not contain the answer, the assistant says so. Citations that do not exist are removed, and
                admins can see usage, processing problems and the results of repeatable quality tests.
              </p>
            </div>
            <div className="grid content-start gap-4 sm:grid-cols-2">
              <SameQuestion who="Ada" access="can open People and policies">
                Full-time employees receive 27 days of paid annual leave per calendar year.
                <p className="mt-4 flex items-center gap-2 text-sm font-semibold">
                  <span className="flex size-5 items-center justify-center rounded bg-mark text-xs font-bold">1</span> Employee Handbook
                </p>
              </SameQuestion>
              <SameQuestion who="Max" access="cannot open it">
                <span className="text-muted-foreground">The knowledge base does not contain enough information to answer this question.</span>
              </SameQuestion>
            </div>
          </div>
        </section>
      </main>
      <footer className="bg-frame text-frame-muted">
        <div className="mx-auto flex max-w-[76rem] flex-wrap items-center justify-between gap-x-6 gap-y-4 px-4 py-10 text-sm sm:px-6">
          <Logo />
          <span>A portfolio project</span>
          <Link to="/status" className="underline underline-offset-4 hover:text-white">System status</Link>
        </div>
      </footer>
    </div>
  );
}
