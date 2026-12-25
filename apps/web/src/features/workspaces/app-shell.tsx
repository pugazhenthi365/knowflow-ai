import type { MessageOut, MyInvitationsOut, SessionOut } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleUser, LogOut, Mail } from "lucide-react";
import type { ReactNode } from "react";

import { FormError } from "@/components/form/form-error";
import { Logo, LogoMark } from "@/components/logo";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { sessionKey } from "@/features/auth/use-session";
import { apiGet, apiPost } from "@/lib/api";
import { setLastWorkspace } from "@/lib/last-workspace";
import { Link, navigate } from "@/lib/router";
import { cn } from "@/lib/utils";

import { WorkspaceNav } from "./workspace-nav";
import { useWorkspace } from "./workspace-pages";

export const myInvitationsKey = ["invitations", "mine"] as const;

export function useMyInvitations() {
  return useQuery({
    queryKey: myInvitationsKey,
    queryFn: ({ signal }) => apiGet<MyInvitationsOut>("/invitations", { signal }),
  });
}

function WorkspaceSwitcher({ session, currentId }: { session: SessionOut; currentId: string | null }) {
  return (
    <Select
      aria-label="Switch workspace"
      className="select-arrow-light min-w-0 flex-1 truncate border-white/25 bg-frame-raised font-semibold text-white hover:border-white focus-visible:border-white focus-visible:ring-white lg:w-full lg:flex-none [&_option]:bg-white [&_option]:text-foreground"
      value={currentId ?? ""}
      onChange={(event) => {
        const id = event.target.value;
        if (id === "__new__") navigate("/workspaces/new");
        else if (id) navigate(`/w/${id}`);
      }}
    >
      {!currentId && <option value="">Choose a workspace…</option>}
      {session.workspaces.map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
        </option>
      ))}
      <option value="__new__">+ New workspace</option>
    </Select>
  );
}

function VerifyEmailBanner() {
  const resend = useMutation({ mutationFn: () => apiPost<MessageOut>("/auth/verify-email/resend") });
  return (
    <Alert variant="warning" className="rounded-none sm:px-6 lg:px-10">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span>Verify your email address to accept workspace invitations. Check your inbox for the link.</span>
        {resend.isSuccess ? (
          <span className="font-medium">New link sent.</span>
        ) : (
          <Button size="sm" variant="outline" onClick={() => resend.mutate()} disabled={resend.isPending}>
            Resend link
          </Button>
        )}
        {resend.isError && <FormError error={resend.error} />}
      </div>
    </Alert>
  );
}

function Sidebar({ workspaceId }: { workspaceId: string }) {
  const workspace = useWorkspace(workspaceId);
  return workspace.data ? <WorkspaceNav workspace={workspace.data} /> : null;
}

/** A row on the green frame. */
const FRAME_ITEM =
  "flex h-10 items-center gap-2.5 rounded-md px-2.5 text-sm font-medium text-frame-muted hover:bg-frame-raised hover:text-white focus-visible:outline-2 focus-visible:outline-white [&_svg]:size-[18px] [&_svg]:shrink-0";

export function AppShell({
  session,
  workspaceId = null,
  wide = false,
  children,
}: {
  session: SessionOut;
  workspaceId?: string | null;
  /** Use the full width, for pages with their own columns. */
  wide?: boolean;
  children: ReactNode;
}) {
  const client = useQueryClient();
  const invitations = useMyInvitations();
  const pending = invitations.data?.invitations.length ?? 0;

  const signOut = useMutation({
    mutationFn: (everywhere: boolean) => apiPost<void>(everywhere ? "/auth/logout-all" : "/auth/logout"),
    onSuccess: () => {
      client.clear();
      client.setQueryData(sessionKey, null);
      setLastWorkspace(null);
      navigate("/login?notice=signed-out", { replace: true });
    },
  });

  return (
    <div className="flex min-h-screen flex-col lg:grid lg:grid-cols-[15rem_minmax(0,1fr)] lg:bg-linear-to-r lg:from-frame lg:from-[15rem] lg:to-background lg:to-[15rem]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:text-foreground focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="z-20 flex flex-wrap items-center gap-x-3 gap-y-2 bg-frame px-4 pt-3 text-frame-foreground lg:sticky lg:top-0 lg:h-screen lg:flex-col lg:flex-nowrap lg:items-stretch lg:gap-6 lg:overflow-y-auto lg:px-4 lg:py-5">
        <Link to="/" className="shrink-0 rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white" aria-label="KnowFlow AI home">
          <LogoMark className="lg:hidden" />
          <Logo className="hidden px-1 lg:flex" />
        </Link>
        <WorkspaceSwitcher session={session} currentId={workspaceId} />
        {workspaceId && <Sidebar workspaceId={workspaceId} />}
        <nav className={cn("flex items-center gap-1 lg:mt-auto lg:flex-col lg:items-stretch", !workspaceId && "max-lg:pb-3")} aria-label="Account">
          <Link to="/invitations" aria-label={`Invitations${pending ? ` (${pending} pending)` : ""}`} className={FRAME_ITEM}>
            <Mail aria-hidden="true" />
            <span className="hidden lg:inline">Invitations</span>
            {pending > 0 && <Badge className="lg:ml-auto">{pending}</Badge>}
          </Link>
          <details className="relative">
            <summary className={cn(FRAME_ITEM, "list-none")} data-testid="account-menu">
              <span className="sr-only">Account menu: </span>
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-signal text-xs font-bold text-frame lg:-ml-1" aria-hidden="true">
                {session.user.display_name.slice(0, 1).toUpperCase()}
              </span>
              <span className="sr-only truncate lg:not-sr-only lg:truncate">{session.user.display_name}</span>
            </summary>
            <div className="absolute right-0 z-30 mt-1 w-64 rounded-lg border bg-card p-2 text-foreground shadow-xl lg:fixed lg:bottom-20 lg:left-4 lg:right-auto lg:mt-0">
              <p className="truncate border-b px-3 pb-2 pt-1 text-[13px] text-muted-foreground">{session.user.email}</p>
              <Button asChild variant="ghost" size="sm" className="mt-1 w-full justify-start">
                <Link to="/account" onClick={(e) => e.currentTarget.closest("details")?.removeAttribute("open")}>
                  <CircleUser aria-hidden="true" /> Account settings
                </Link>
              </Button>
              <Button variant="ghost" size="sm" className="w-full justify-start" onClick={() => signOut.mutate(false)}>
                <LogOut aria-hidden="true" /> Sign out
              </Button>
              <Button variant="ghost" size="sm" className="w-full justify-start" onClick={() => signOut.mutate(true)}>
                <LogOut aria-hidden="true" /> Sign out on all devices
              </Button>
            </div>
          </details>
        </nav>
      </header>
      <div className="flex min-w-0 flex-1 flex-col">
        {!session.user.email_verified && <VerifyEmailBanner />}
        <main id="main" className={cn("flex w-full flex-1 flex-col bg-background px-4 py-6 sm:px-6 lg:px-10 lg:py-9", !wide && "max-w-[72rem]")}>
          {children}
        </main>
      </div>
    </div>
  );
}
