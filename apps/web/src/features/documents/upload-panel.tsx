import type { CollectionOut, DocumentOut } from "@knowflow/shared";
import { isProcessing, UPLOAD_EXTENSIONS } from "@knowflow/shared";
import { useQuery } from "@tanstack/react-query";
import { CloudUpload } from "lucide-react";
import { type DragEvent, useId, useRef, useState } from "react";

import { Loading } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, apiGet } from "@/lib/api";
import { Link } from "@/lib/router";
import { cn } from "@/lib/utils";

import { documentKey, fileProblem, POLL_MS, uploadDocument, useRefreshDocuments } from "./api";
import { DocumentStatusBadge } from "./status";

interface Upload {
  key: number;
  name: string;
  document?: DocumentOut;
  error?: string;
}

/** One uploaded file: follows the real processing status until it is ready or has failed. */
function UploadRow({ workspaceId, upload }: { workspaceId: string; upload: Upload }) {
  const id = upload.document?.id;
  const { data } = useQuery({
    queryKey: documentKey(workspaceId, id ?? ""),
    queryFn: ({ signal }) => apiGet<DocumentOut>(`/workspaces/${workspaceId}/documents/${id}`, { signal }),
    enabled: Boolean(id),
    ...(upload.document ? { initialData: upload.document } : {}),
    refetchInterval: (q) => (q.state.data && isProcessing(q.state.data.status) ? POLL_MS : false),
  });
  const error = upload.error ?? (data?.status === "failed" ? data.error_message : null);
  return (
    <li className="flex flex-col gap-1 py-2 text-sm" data-testid={`upload-${upload.name}`}>
      <div className="flex items-center justify-between gap-3">
        <span className="min-w-0 truncate font-medium">
          {data?.status === "indexed" ? (
            <Link className="text-primary underline" to={`/w/${workspaceId}/documents/${data.id}`}>
              {upload.name}
            </Link>
          ) : (
            upload.name
          )}
        </span>
        {upload.error ? (
          <DocumentStatusBadge status="failed" />
        ) : data ? (
          <DocumentStatusBadge status={data.status} />
        ) : (
          <Loading label="Uploading…" />
        )}
      </div>
      {error && <p className="text-destructive">{error}</p>}
    </li>
  );
}

export function UploadPanel({ workspaceId, collections, defaultCollectionId }: {
  workspaceId: string;
  /** Only collections the user may add documents to. */
  collections: CollectionOut[];
  defaultCollectionId?: string | undefined;
}) {
  const refresh = useRefreshDocuments(workspaceId);
  const input = useRef<HTMLInputElement>(null);
  const nextKey = useRef(0);
  const selectId = useId();
  const [chosen, setChosen] = useState(defaultCollectionId ?? "");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const collectionId = collections.some((c) => c.id === chosen) ? chosen : (collections[0]?.id ?? "");

  async function add(files: File[]) {
    if (!files.length || !collectionId || busy) return;
    const batch = files.map((file) => {
      nextKey.current += 1;
      const problem = fileProblem(file);
      return { file, upload: { key: nextKey.current, name: file.name, ...(problem ? { error: problem } : {}) } as Upload };
    });
    setUploads((current) => [...batch.map((b) => b.upload), ...current]);
    setBusy(true);
    // One at a time: predictable for the server, and one failure does not stop the others.
    for (const { file, upload } of batch) {
      if (upload.error) continue;
      let change: Partial<Upload>;
      try {
        change = { document: await uploadDocument(workspaceId, collectionId, file) };
      } catch (error) {
        change = { error: error instanceof ApiError ? error.message : "The upload failed. Please try again." };
      }
      setUploads((current) => current.map((u) => (u.key === upload.key ? { ...u, ...change } : u)));
    }
    setBusy(false);
    await refresh();
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    void add([...event.dataTransfer.files]);
  }

  return (
    <Card className="border-0 bg-muted">
      <CardHeader>
        <CardTitle>Upload documents</CardTitle>
        <CardDescription>PDF, Word (.docx), text or Markdown. Scanned PDFs without text cannot be read.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={selectId}>Add to collection</Label>
          <Select id={selectId} className="w-full sm:max-w-xs" value={collectionId} disabled={busy} onChange={(e) => setChosen(e.target.value)}>
            {collections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={drop}
          className={cn(
            "flex flex-col items-center gap-2 rounded-lg border-2 border-dashed border-input bg-card px-4 py-9 text-center",
            dragging && "border-primary bg-signal",
          )}
        >
          <CloudUpload className="size-7 text-primary" aria-hidden="true" />
          <p className="hidden text-sm text-muted-foreground sm:block">Drop files here, or</p>
          <input
            ref={input}
            type="file"
            multiple
            hidden
            data-testid="file-input"
            accept={UPLOAD_EXTENSIONS.join(",")}
            onChange={(e) => {
              const files = [...(e.target.files ?? [])];
              e.target.value = ""; // so the same file can be chosen again
              void add(files);
            }}
          />
          <Button onClick={() => input.current?.click()} disabled={busy}>
            Choose files
          </Button>
        </div>
        {uploads.length > 0 && (
          <ul className="divide-y" aria-label="Upload progress" aria-live="polite">
            {uploads.map((u) => (
              <UploadRow key={u.key} workspaceId={workspaceId} upload={u} />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
