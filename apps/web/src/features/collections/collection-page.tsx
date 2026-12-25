import type { CollectionMemberOut, CollectionOut, CollectionRole, MemberOut, WorkspaceOut } from "@knowflow/shared";
import { hasRole } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { type FormEvent, useId, useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { Loading, PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { collectionsKey, documentsKey } from "@/features/documents/api";
import { membersKey } from "@/features/workspaces/workspace-pages";
import { ApiError, apiDelete, apiGet, apiPatch, apiPut } from "@/lib/api";
import { plural } from "@/lib/format";
import { Link, navigate } from "@/lib/router";

import { ACCESS_LABELS } from "./collections-page";

const collectionKey = (workspaceId: string, id: string) => ["workspace", workspaceId, "collection", id] as const;

function AccessSection({ workspaceId, collection }: { workspaceId: string; collection: CollectionOut }) {
  const client = useQueryClient();
  const personId = useId();
  const roleId = useId();
  const [person, setPerson] = useState("");
  const [role, setRole] = useState<CollectionRole>("viewer");
  const base = `/workspaces/${workspaceId}/collections/${collection.id}/members`;
  const key = [...collectionKey(workspaceId, collection.id), "members"];
  const granted = useQuery({ queryKey: key, queryFn: ({ signal }) => apiGet<CollectionMemberOut[]>(base, { signal }) });
  const people = useQuery({
    queryKey: membersKey(workspaceId),
    queryFn: ({ signal }) => apiGet<MemberOut[]>(`/workspaces/${workspaceId}/members`, { signal }),
  });
  const refresh = () => client.invalidateQueries({ queryKey: key });
  const grant = useMutation({
    mutationFn: (g: { userId: string; role: CollectionRole }) => apiPut<void>(`${base}/${g.userId}`, { role: g.role }),
    onSuccess: async () => {
      setPerson("");
      await refresh();
    },
  });
  const revoke = useMutation({ mutationFn: (userId: string) => apiDelete(`${base}/${userId}`), onSuccess: refresh });

  const withAccess = new Set(granted.data?.map((m) => m.user_id));
  // Owners and admins can already read every collection.
  const candidates = (people.data ?? []).filter((m) => m.role === "member" && !withAccess.has(m.user_id));

  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Who has access</CardTitle>
        <CardDescription>
          Workspace owners and admins always have access. Members only see this collection if you add them here. Viewers can read and
          ask questions; editors can also upload, change and delete documents.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {candidates.length > 0 ? (
          <form
            className="flex flex-col gap-3 sm:flex-row sm:items-end"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              grant.mutate({ userId: person, role });
            }}
          >
            <div className="flex flex-1 flex-col gap-1.5">
              <Label htmlFor={personId}>Member</Label>
              <Select id={personId} className="w-full" value={person} onChange={(e) => setPerson(e.target.value)}>
                <option value="">Choose a member…</option>
                {candidates.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name} ({m.email})
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={roleId}>Access</Label>
              <Select id={roleId} value={role} onChange={(e) => setRole(e.target.value as CollectionRole)}>
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </Select>
            </div>
            <Button type="submit" disabled={!person || grant.isPending}>
              Give access
            </Button>
          </form>
        ) : (
          people.data && <p className="text-sm text-muted-foreground">There are no other members to add.</p>
        )}
        <FormError error={grant.error ?? revoke.error ?? granted.error ?? people.error} />
        {granted.isPending && <Loading label="Loading access…" />}
        {granted.data && granted.data.length > 0 && (
          <ul className="divide-y rounded-md border" aria-label="People with access">
            {granted.data.map((m) => (
              <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2" data-testid={`access-${m.email}`}>
                <div className="min-w-0 text-sm">
                  <p className="truncate font-semibold">{m.display_name}</p>
                  <p className="truncate text-muted-foreground">{m.email}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Select
                    aria-label={`Access for ${m.display_name}`}
                    value={m.role}
                    disabled={grant.isPending}
                    onChange={(e) => grant.mutate({ userId: m.user_id, role: e.target.value as CollectionRole })}
                  >
                    <option value="viewer">Viewer</option>
                    <option value="editor">Editor</option>
                  </Select>
                  <Button size="sm" variant="outline" disabled={revoke.isPending} onClick={() => revoke.mutate(m.user_id)}
                          aria-label={`Remove access for ${m.display_name}`}>
                    Remove
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function DetailsSection({ workspaceId, collection }: { workspaceId: string; collection: CollectionOut }) {
  const client = useQueryClient();
  const [name, setName] = useState(collection.name);
  const [description, setDescription] = useState(collection.description ?? "");
  const url = `/workspaces/${workspaceId}/collections/${collection.id}`;
  const save = useMutation({
    mutationFn: () => apiPatch<CollectionOut>(url, { name, description: description || null }),
    onSuccess: async (updated) => {
      client.setQueryData(collectionKey(workspaceId, collection.id), updated);
      await client.invalidateQueries({ queryKey: collectionsKey(workspaceId) });
    },
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(url),
    onSuccess: async () => {
      navigate(`/w/${workspaceId}/collections`, { replace: true });
      await client.invalidateQueries({ queryKey: collectionsKey(workspaceId) });
      await client.invalidateQueries({ queryKey: documentsKey(workspaceId) });
    },
  });
  const unchanged = name.trim() === collection.name && description.trim() === (collection.description ?? "");
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="flex-1">
            <Field label="Name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="flex-[2]">
            <Field label="Description" value={description} maxLength={1000} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <Button type="submit" disabled={unchanged || !name.trim() || save.isPending}>
            Save
          </Button>
        </form>
        {save.isSuccess && unchanged && <Alert variant="success">Saved.</Alert>}
        <div>
          <ConfirmButton
            question={`Delete "${collection.name}" and ${plural(collection.document_count, "document")}? This cannot be undone.`}
            confirmLabel="Delete everything"
            onConfirm={() => remove.mutate()}
            disabled={remove.isPending}
          >
            Delete collection
          </ConfirmButton>
        </div>
        <FormError error={save.error ?? remove.error} />
      </CardContent>
    </Card>
  );
}

export function CollectionPage({ workspace, collectionId }: { workspace: WorkspaceOut; collectionId: string }) {
  const { data: collection, error, isPending } = useQuery({
    queryKey: collectionKey(workspace.id, collectionId),
    queryFn: ({ signal }) => apiGet<CollectionOut>(`/workspaces/${workspace.id}/collections/${collectionId}`, { signal }),
  });
  const back = (
    <Link to={`/w/${workspace.id}/collections`} className="inline-flex items-center gap-1 self-start text-sm font-semibold text-primary underline-offset-4 hover:underline">
      <ArrowLeft className="size-4" aria-hidden="true" /> All collections
    </Link>
  );
  if (isPending) return <Loading label="Loading collection…" />;
  if (error || !collection)
    return (
      <div className="flex flex-col gap-4">
        {back}
        <PageHeader title="Collection not available" description="It was deleted, or you do not have access to it." />
        {!(error instanceof ApiError && error.status === 404) && <FormError error={error} />}
      </div>
    );
  return (
    <div className="flex flex-col gap-8">
      {back}
      <PageHeader
        title={collection.name}
        description={collection.description}
        actions={
          <>
            <Badge variant="label">{ACCESS_LABELS[collection.access]}</Badge>
            <Button asChild>
              <Link to={`/w/${workspace.id}/documents?collection=${collection.id}`}>
                Open {plural(collection.document_count, "document")}
              </Link>
            </Button>
          </>
        }
      />
      {hasRole(workspace.role, "admin") && (
        <>
          <AccessSection workspaceId={workspace.id} collection={collection} />
          <DetailsSection key={collection.id} workspaceId={workspace.id} collection={collection} />
        </>
      )}
    </div>
  );
}
