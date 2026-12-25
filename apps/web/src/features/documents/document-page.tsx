import type { CollectionOut, DocumentOut, Page, PassageOut, WorkspaceOut } from "@knowflow/shared";
import { isProcessing } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, RefreshCw } from "lucide-react";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { Loading, PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, apiDelete, apiGet, apiPatch, apiPost } from "@/lib/api";
import { formatBytes, formatDateTime, plural } from "@/lib/format";
import { Link, navigate, useLocation } from "@/lib/router";
import { cn } from "@/lib/utils";

import { documentKey, POLL_MS, useCollections, useRefreshDocuments } from "./api";
import { DocumentStatusBadge } from "./status";

const PASSAGES_PER_PAGE = 20;

function passageLabel(p: PassageOut): string {
  return [p.page_number ? `Page ${p.page_number}` : null, p.section].filter(Boolean).join(" · ") || `Passage ${p.index + 1}`;
}

/** Highlights line by line, so empty lines stay empty. */
function Marked({ text }: { text: string }) {
  return text.split(/(\n+)/).map((part, i) =>
    part.trim() ? (
      <span key={i} className="marker">
        {part}
      </span>
    ) : (
      part
    ),
  );
}

function Passages({ base, document, targetId }: { base: string; document: DocumentOut; targetId: string | null }) {
  const [manualPage, setManualPage] = useState<number | null>(null);
  const target = useQuery({
    queryKey: ["passage", document.id, targetId],
    queryFn: ({ signal }) => apiGet<PassageOut>(`${base}/passages/${targetId}`, { signal }),
    enabled: Boolean(targetId),
  });
  const page = manualPage ?? Math.floor((target.data?.index ?? 0) / PASSAGES_PER_PAGE);
  const passages = useQuery({
    // indexed_at changes when the document is processed again, which replaces every passage.
    queryKey: ["passages", document.id, document.indexed_at, page],
    queryFn: ({ signal }) =>
      apiGet<Page<PassageOut>>(`${base}/passages?limit=${PASSAGES_PER_PAGE}&offset=${page * PASSAGES_PER_PAGE}`, { signal }),
    enabled: !targetId || !target.isPending,
  });

  const highlighted = useRef<HTMLLIElement>(null);
  const loaded = passages.data !== undefined;
  useEffect(() => {
    if (!loaded || !targetId || manualPage !== null) return;
    highlighted.current?.scrollIntoView?.({ block: "center" });
    highlighted.current?.focus({ preventScroll: true });
  }, [loaded, targetId, manualPage]);

  const pages = Math.ceil((passages.data?.total ?? 0) / PASSAGES_PER_PAGE);
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Extracted text</CardTitle>
        <CardDescription>The passages the assistant searches and cites. Neighbouring passages overlap a little.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {target.error instanceof ApiError && target.error.status === 404 && (
          <Alert variant="warning">The cited passage no longer exists because this document was processed again.</Alert>
        )}
        {passages.isPending && <Loading label="Loading text…" />}
        <FormError error={passages.error} />
        <ol className="flex flex-col gap-7" aria-label="Passages">
          {passages.data?.items.map((p) => {
            const active = p.id === targetId;
            return (
              <li
                key={p.id}
                ref={active ? highlighted : undefined}
                tabIndex={active ? -1 : undefined}
                aria-current={active ? "true" : undefined}
                data-testid={active ? "cited-passage" : undefined}
                className={cn("border-l-[3px] border-border py-1 pl-5 outline-none", active && "border-mark")}
              >
                <p className="mb-1.5 text-[13px] font-semibold text-muted-foreground">
                  {passageLabel(p)}
                  {active && <span className="text-primary"> · Cited passage</span>}
                </p>
                <p className="whitespace-pre-wrap break-words text-[15px] leading-[1.75]">{active ? <Marked text={p.text} /> : p.text}</p>
              </li>
            );
          })}
        </ol>
        {pages > 1 && (
          <div className="flex items-center justify-between text-sm text-muted-foreground">
            <span>
              Part {page + 1} of {pages}
            </span>
            <span className="flex gap-2">
              <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setManualPage(page - 1)}>
                Previous
              </Button>
              <Button size="sm" variant="outline" disabled={page + 1 >= pages} onClick={() => setManualPage(page + 1)}>
                Next
              </Button>
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function EditSection({ workspaceId, document, collections }: {
  workspaceId: string;
  document: DocumentOut;
  collections: CollectionOut[];
}) {
  const client = useQueryClient();
  const refresh = useRefreshDocuments(workspaceId);
  const selectId = useId();
  const [title, setTitle] = useState(document.title);
  const [collectionId, setCollectionId] = useState(document.collection_id);
  const url = `/workspaces/${workspaceId}/documents/${document.id}`;
  const save = useMutation({
    mutationFn: () => apiPatch<DocumentOut>(url, { title, collection_id: collectionId }),
    onSuccess: async (updated) => {
      client.setQueryData(documentKey(workspaceId, document.id), updated);
      await refresh();
    },
  });
  const reprocess = useMutation({
    mutationFn: () => apiPost<DocumentOut>(`${url}/reprocess`),
    onSuccess: async (updated) => {
      client.setQueryData(documentKey(workspaceId, document.id), updated);
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(url),
    onSuccess: async () => {
      navigate(`/w/${workspaceId}/documents`, { replace: true });
      client.removeQueries({ queryKey: documentKey(workspaceId, document.id) });
      await refresh();
    },
  });
  const unchanged = title.trim() === document.title && collectionId === document.collection_id;

  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Manage</CardTitle>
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
            <Field label="Title" value={title} maxLength={255} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={selectId}>Collection</Label>
            <Select id={selectId} value={collectionId} onChange={(e) => setCollectionId(e.target.value)}>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>
          <Button type="submit" disabled={unchanged || !title.trim() || save.isPending}>
            Save
          </Button>
        </form>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => reprocess.mutate()} disabled={reprocess.isPending || isProcessing(document.status)}>
            <RefreshCw aria-hidden="true" /> Process again
          </Button>
          <ConfirmButton
            question="Delete this document for everyone?"
            confirmLabel="Delete"
            onConfirm={() => remove.mutate()}
            disabled={remove.isPending}
          >
            Delete document
          </ConfirmButton>
        </div>
        <FormError error={save.error ?? reprocess.error ?? remove.error} />
        {save.isSuccess && unchanged && <Alert variant="success">Saved.</Alert>}
      </CardContent>
    </Card>
  );
}

export function DocumentPage({ workspace, documentId }: { workspace: WorkspaceOut; documentId: string }) {
  const { search } = useLocation();
  const base = `/workspaces/${workspace.id}/documents/${documentId}`;
  const collections = useCollections(workspace.id);
  const { data: document, error, isPending } = useQuery({
    queryKey: documentKey(workspace.id, documentId),
    queryFn: ({ signal }) => apiGet<DocumentOut>(base, { signal }),
    refetchInterval: (q) => (q.state.data && isProcessing(q.state.data.status) ? POLL_MS : false),
  });
  const back = (
    <Link to={`/w/${workspace.id}/documents`} className="inline-flex items-center gap-1 self-start text-sm font-semibold text-primary underline-offset-4 hover:underline">
      <ArrowLeft className="size-4" aria-hidden="true" /> All documents
    </Link>
  );

  if (isPending) return <Loading label="Loading document…" />;
  if (error || !document)
    return (
      <div className="flex flex-col gap-4">
        {back}
        <PageHeader title="Document not available" description="It was deleted, or you do not have access to it." />
        {!(error instanceof ApiError && error.status === 404) && <FormError error={error} />}
      </div>
    );

  const editable = (collections.data ?? []).filter((c) => c.access !== "viewer");
  const canEdit = editable.some((c) => c.id === document.collection_id);
  const passageId = search.get("passage");
  const facts: [string, string][] = [
    ["Collection", document.collection_name],
    ["File", `${document.original_filename} (${formatBytes(document.size_bytes)})`],
    ["Length", [document.page_count ? plural(document.page_count, "page") : null, plural(document.chunk_count, "passage")].filter(Boolean).join(", ")],
    ["Uploaded", `${formatDateTime(document.created_at)}${document.uploaded_by ? ` by ${document.uploaded_by}` : ""}`],
  ];

  return (
    <div className="flex flex-col gap-8">
      {back}
      <PageHeader
        title={document.title}
        actions={
          <>
            <DocumentStatusBadge status={document.status} />
            <Button asChild variant="outline">
              <a href={`/api${base}/content`} download>
                <Download aria-hidden="true" /> Download
              </a>
            </Button>
          </>
        }
      />
      <dl className="grid gap-x-10 gap-y-2.5 rounded-xl bg-muted p-5 text-sm sm:grid-cols-2">
        {facts.map(([term, value]) => (
          <div key={term} className="flex gap-2">
            <dt className="w-24 shrink-0 text-muted-foreground">{term}</dt>
            <dd className="min-w-0 break-words font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      {isProcessing(document.status) && (
        <Alert>This document is being processed. The page updates by itself when it is ready.</Alert>
      )}
      {document.status === "failed" && (
        <Alert variant="error">Processing failed. {document.error_message}</Alert>
      )}
      {document.status === "indexed" && (
        <Passages key={passageId} base={base} document={document} targetId={passageId} />
      )}
      {canEdit && <EditSection key={document.id} workspaceId={workspace.id} document={document} collections={editable} />}
    </div>
  );
}
