import type { CollectionOut, WorkspaceOut } from "@knowflow/shared";
import { hasRole } from "@knowflow/shared";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderLock } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { EmptyState, Loading, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { collectionsKey, useCollections } from "@/features/documents/api";
import { apiPost } from "@/lib/api";
import { plural } from "@/lib/format";
import { Link, navigate } from "@/lib/router";

export const ACCESS_LABELS: Record<CollectionOut["access"], string> = {
  manager: "Can manage",
  editor: "Can edit",
  viewer: "Can view",
};

function CreateForm({ workspaceId }: { workspaceId: string }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const create = useMutation({
    mutationFn: () => apiPost<CollectionOut>(`/workspaces/${workspaceId}/collections`, { name, description: description || null }),
    onSuccess: async (created) => {
      await client.invalidateQueries({ queryKey: collectionsKey(workspaceId) });
      navigate(`/w/${workspaceId}/collections/${created.id}`);
    },
  });
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>New collection</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <div className="flex-1">
            <Field label="Name" value={name} maxLength={120} placeholder="e.g. HR policies" onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="flex-[2]">
            <Field label="Description (optional)" value={description} maxLength={1000} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <Button type="submit" disabled={!name.trim() || create.isPending}>
            Create collection
          </Button>
        </form>
        {create.error && (
          <div className="mt-3">
            <FormError error={create.error} />
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function CollectionsPage({ workspace }: { workspace: WorkspaceOut }) {
  const collections = useCollections(workspace.id);
  const isAdmin = hasRole(workspace.role, "admin");
  return (
    <div className="flex flex-col gap-8">
      <PageHeader
        title="Collections"
        description={
          isAdmin
            ? "Collections group documents and decide who can read them. Owners and admins see all of them."
            : "Groups of documents that have been shared with you."
        }
      />
      {isAdmin && <CreateForm workspaceId={workspace.id} />}
      {collections.isPending && <Loading label="Loading collections…" />}
      <FormError error={collections.error} />
      {collections.data?.length === 0 && (
        <EmptyState icon={<FolderLock />} title="No collections yet">
          <p>{isAdmin ? "Create one above, then upload documents to it." : "Ask an admin of this workspace to give you access to a collection."}</p>
        </EmptyState>
      )}
      <ul className="grid gap-4 sm:grid-cols-2" aria-label="Collections">
        {collections.data?.map((c) => (
          <li key={c.id}>
            <Card className="relative flex h-full min-h-36 flex-col gap-2 border-0 bg-muted p-5 transition-colors hover:bg-accent">
              <div className="flex items-start justify-between gap-2">
                <Link to={`/w/${workspace.id}/collections/${c.id}`} className="min-w-0 break-words font-display text-lg font-bold leading-snug tracking-tight after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:rounded-xl focus-visible:after:ring-2 focus-visible:after:ring-ring">
                  {c.name}
                </Link>
                <Badge variant="outline">{ACCESS_LABELS[c.access]}</Badge>
              </div>
              {c.description && <p className="line-clamp-2 text-sm text-muted-foreground">{c.description}</p>}
              <p className="mt-auto pt-3 text-sm font-semibold">{plural(c.document_count, "document")}</p>
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}
