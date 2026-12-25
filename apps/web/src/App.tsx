import type { SessionOut, WorkspaceOut } from "@knowflow/shared";
import { type ReactNode, useEffect } from "react";

import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { AccountPage } from "@/features/account/account-page";
import { AdminPage } from "@/features/admin/admin-page";
import {
  ForgotPasswordPage,
  homeFor,
  LoginPage,
  RegisterPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from "@/features/auth/auth-pages";
import { useSession } from "@/features/auth/use-session";
import { ChatPage } from "@/features/chat/chat-page";
import { CollectionPage } from "@/features/collections/collection-page";
import { CollectionsPage } from "@/features/collections/collections-page";
import { DocumentPage } from "@/features/documents/document-page";
import { LibraryPage } from "@/features/documents/library-page";
import { InvitationsPage } from "@/features/invitations/invitations-page";
import { LandingPage } from "@/features/landing/landing-page";
import { SystemStatus } from "@/features/system/system-status";
import { AppShell } from "@/features/workspaces/app-shell";
import { WorkspaceHomePage } from "@/features/workspaces/home-page";
import { WorkspaceSettingsPage } from "@/features/workspaces/settings-page";
import { NewWorkspacePage, WorkspaceRoute } from "@/features/workspaces/workspace-pages";
import { Link, matchPath, navigate, useLocation } from "@/lib/router";

const PUBLIC_ONLY = ["/login", "/register", "/forgot-password"];

function Redirect({ to }: { to: string }) {
  useEffect(() => navigate(to, { replace: true }), [to]);
  return null;
}

function NotFound() {
  return (
    <Card className="max-w-md">
      <CardHeader>
        <h1 className="text-xl font-bold tracking-tight">Page not found</h1>
        <CardDescription>The page you are looking for does not exist.</CardDescription>
      </CardHeader>
      <CardContent>
        <Button asChild variant="outline">
          <Link to="/">Go home</Link>
        </Button>
      </CardContent>
    </Card>
  );
}

function StatusPage() {
  return (
    <div className="min-h-screen">
      <header className="bg-frame px-4 py-4 sm:px-6">
        <Link to="/" className="mx-auto flex max-w-3xl" aria-label="KnowFlow AI home">
          <Logo />
        </Link>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
        <h1 className="mb-6 text-[2rem] font-bold leading-tight tracking-tight">KnowFlow AI status</h1>
        <SystemStatus />
      </main>
    </div>
  );
}

export function App() {
  const { pathname } = useLocation();
  // Pages that work signed in or out, without loading the session.
  if (pathname === "/verify-email") return <VerifyEmailPage />;
  if (pathname === "/reset-password") return <ResetPasswordPage />;
  if (pathname === "/status") return <StatusPage />;
  return <SessionRoutes />;
}

/** The page below /w/:workspaceId, or null when the path is unknown. */
function workspacePage(pathname: string, session: SessionOut): ((workspace: WorkspaceOut) => ReactNode) | null {
  if (matchPath("/w/:w", pathname)) return (w) => <WorkspaceHomePage workspace={w} />;
  if (matchPath("/w/:w/chat", pathname)) return (w) => <ChatPage workspace={w} conversationId={null} />;
  if (matchPath("/w/:w/documents", pathname)) return (w) => <LibraryPage workspace={w} />;
  if (matchPath("/w/:w/collections", pathname)) return (w) => <CollectionsPage workspace={w} />;
  if (matchPath("/w/:w/admin", pathname)) return (w) => <AdminPage workspace={w} />;
  if (matchPath("/w/:w/settings", pathname)) return (w) => <WorkspaceSettingsPage workspaceId={w.id} session={session} />;
  const chat = matchPath("/w/:w/chat/:id", pathname);
  if (chat) return (w) => <ChatPage workspace={w} conversationId={chat.id as string} />;
  const document = matchPath("/w/:w/documents/:id", pathname);
  if (document) return (w) => <DocumentPage key={document.id} workspace={w} documentId={document.id as string} />;
  const collection = matchPath("/w/:w/collections/:id", pathname);
  if (collection) return (w) => <CollectionPage key={collection.id} workspace={w} collectionId={collection.id as string} />;
  return null;
}

function SessionRoutes() {
  const { pathname, search } = useLocation();
  const session = useSession();

  if (session.isPending) {
    return (
      <p role="status" className="p-10 text-center text-sm text-muted-foreground">
        Loading…
      </p>
    );
  }
  if (session.isError) {
    return (
      <main className="mx-auto max-w-3xl px-4 py-10">
        <SystemStatus />
      </main>
    );
  }

  const current = session.data;
  if (!current) {
    if (pathname === "/login") return <LoginPage />;
    if (pathname === "/register") return <RegisterPage />;
    if (pathname === "/forgot-password") return <ForgotPasswordPage />;
    if (pathname === "/") return <LandingPage />;
    const next = `?next=${encodeURIComponent(pathname + (search.size ? `?${search}` : ""))}`;
    return <Redirect to={`/login${next}`} />;
  }

  if (PUBLIC_ONLY.includes(pathname) || pathname === "/") return <Redirect to={homeFor(current, search.get("next"))} />;

  const workspaceId = pathname.startsWith("/w/") ? (pathname.split("/")[2] ?? null) : null;
  const inWorkspace = workspaceId ? workspacePage(pathname, current) : null;

  let page;
  if (workspaceId && inWorkspace)
    page = (
      <WorkspaceRoute key={workspaceId} workspaceId={workspaceId}>
        {inWorkspace}
      </WorkspaceRoute>
    );
  else if (pathname === "/workspaces/new") page = <NewWorkspacePage isFirst={current.workspaces.length === 0} />;
  else if (pathname === "/account") page = <AccountPage session={current} />;
  else if (pathname === "/invitations") page = <InvitationsPage />;
  else page = <NotFound />;

  return (
    <AppShell session={current} workspaceId={workspaceId} wide={pathname.startsWith(`/w/${workspaceId}/chat`)}>
      {page}
    </AppShell>
  );
}
