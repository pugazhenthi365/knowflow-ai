import type { WorkspaceOut } from "@knowflow/shared";
import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";

import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { Loading } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useRefreshSession } from "@/features/auth/use-session";
import { ApiError, apiGet, apiPost } from "@/lib/api";
import { setLastWorkspace } from "@/lib/last-workspace";
import { Link, navigate } from "@/lib/router";

export const workspaceKey = (id: string) => ["workspace", id] as const;
export const membersKey = (id: string) => ["workspace", id, "members"] as const;

export function useWorkspace(id: string) {
  return useQuery({
    queryKey: workspaceKey(id),
    queryFn: ({ signal }) => apiGet<WorkspaceOut>(`/workspaces/${id}`, { signal }),
  });
}

export function WorkspaceNotFound() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Workspace not found</CardTitle>
        <CardDescription>It does not exist, or you are not a member of it.</CardDescription>
      </CardHeader>
      <CardContent>
        <Button asChild variant="outline">
          <Link to="/">Go to my workspaces</Link>
        </Button>
      </CardContent>
    </Card>
  );
}

export function RoleBadge({ role }: { role: string }) {
  return (
    <Badge variant="label" className="capitalize">
      {role}
    </Badge>
  );
}

export function NewWorkspacePage({ isFirst }: { isFirst: boolean }) {
  const refresh = useRefreshSession();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => apiPost<WorkspaceOut>("/workspaces", { name }),
    onSuccess: async (workspace) => {
      await refresh();
      navigate(`/w/${workspace.id}`);
    },
  });
  const nameError = create.error instanceof ApiError ? create.error.fieldError("name") : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate();
  }

  return (
    <div className="flex max-w-xl flex-col gap-5">
    <Card>
      <CardHeader>
        <h1 className="text-2xl font-bold leading-tight tracking-tight">{isFirst ? "Create your first workspace" : "New workspace"}</h1>
        <CardDescription>
          A workspace holds your team&apos;s documents and conversations. You will be its owner and can invite others.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          {!nameError && <FormError error={create.error} />}
          <Field label="Workspace name" value={name} maxLength={120} error={nameError} placeholder="e.g. Acme Research"
                 onChange={(e) => setName(e.target.value)} />
          <Button type="submit" disabled={create.isPending || name.trim().length < 2}>
            {create.isPending ? "Creating…" : "Create workspace"}
          </Button>
        </form>
      </CardContent>
    </Card>
    <DemoCard />
    </div>
  );
}

function DemoCard() {
  const refresh = useRefreshSession();
  const open = useMutation({
    mutationFn: () => apiPost<WorkspaceOut>("/demo/workspace"),
    onSuccess: async (workspace) => {
      await refresh();
      navigate(`/w/${workspace.id}`);
    },
  });
  return (
    <Card className="border-0 bg-signal">
      <CardHeader>
        <CardTitle>Just looking around?</CardTitle>
        <CardDescription>
          The demo workspace comes with sample documents of a fictional robotics company and questions to try. Only you can see it, and
          you can delete it at any time.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Button variant="outline" className="self-start" disabled={open.isPending} onClick={() => open.mutate()}>
          {open.isPending ? "Preparing the demo…" : "Open the demo workspace"}
        </Button>
        <FormError error={open.error} />
      </CardContent>
    </Card>
  );
}

/** Loads the workspace for every page below /w/:id and handles "not found" in one place. */
export function WorkspaceRoute({ workspaceId, children }: { workspaceId: string; children: (workspace: WorkspaceOut) => ReactNode }) {
  const workspace = useWorkspace(workspaceId);
  useEffect(() => {
    if (workspace.data) setLastWorkspace(workspace.data.id);
  }, [workspace.data]);
  if (workspace.isPending) return <Loading label="Loading workspace…" />;
  if (workspace.error instanceof ApiError && workspace.error.status === 404) return <WorkspaceNotFound />;
  if (workspace.isError) return <FormError error={workspace.error} />;
  return children(workspace.data);
}
