import { DOCUMENT_STATUSES, type DocumentStatus, hasRole, type WorkspaceOut } from "@knowflow/shared";
import { FileText, FolderPlus, Upload } from "lucide-react";
import { useDeferredValue, useState } from "react";

import { FormError } from "@/components/form/form-error";
import { EmptyState, Loading, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { AiStatusBanner } from "@/features/system/ai-status";
import { Link, navigate, useLocation } from "@/lib/router";

import { PAGE_SIZE, useCollections, useDocuments } from "./api";
import { DocumentRows } from "./document-rows";
import { statusLabel } from "./status";
import { UploadPanel } from "./upload-panel";

export function LibraryPage({ workspace }: { workspace: WorkspaceOut }) {
  const { pathname, search } = useLocation();
  const collections = useCollections(workspace.id);
  const collectionId = search.get("collection") ?? "";
  const [status, setStatus] = useState<DocumentStatus | "">("");
  const [text, setText] = useState("");
  const [offset, setOffset] = useState(0);
  const [showUpload, setShowUpload] = useState(false);
  const query = useDeferredValue(text.trim());
  const documents = useDocuments(workspace.id, { collectionId, status, search: query, offset });

  const editable = (collections.data ?? []).filter((c) => c.access !== "viewer");
  const filtered = Boolean(collectionId || status || query);
  const total = documents.data?.total ?? 0;
  const base = `/w/${workspace.id}`;
  const isAdmin = hasRole(workspace.role, "admin");

  let content;
  if (collections.isPending || documents.isPending) content = <Loading label="Loading documents…" />;
  else if (collections.error || documents.error) content = <FormError error={collections.error ?? documents.error} />;
  else if (collections.data.length === 0)
    content = isAdmin ? (
      <EmptyState icon={<FolderPlus />} title="Create a collection first">
        <p>Every document belongs to a collection, and collections decide who can read it.</p>
        <Button asChild>
          <Link to={`${base}/collections`}>Create a collection</Link>
        </Button>
      </EmptyState>
    ) : (
      <EmptyState icon={<FileText />} title="Nothing shared with you yet">
        <p>Ask an admin of this workspace to give you access to a collection.</p>
      </EmptyState>
    );
  else if (total === 0)
    content = (
      <EmptyState icon={<FileText />} title={filtered ? "No documents match" : "No documents yet"}>
        <p>{filtered ? "Try another name, collection or status." : "Upload a document to start asking questions about it."}</p>
      </EmptyState>
    );
  else
    content = (
      <>
        <DocumentRows base={base} documents={documents.data?.items ?? []} label="Documents" />
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          {total > PAGE_SIZE && (
            <span className="flex gap-2">
              <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
                Previous
              </Button>
              <Button size="sm" variant="outline" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </span>
          )}
        </div>
      </>
    );

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Documents"
        description="Everything you can read in this workspace. The assistant answers from these files."
        actions={
          editable.length > 0 && (
            <Button onClick={() => setShowUpload(!showUpload)} aria-expanded={showUpload}>
              <Upload aria-hidden="true" /> {showUpload ? "Close upload" : "Upload"}
            </Button>
          )
        }
      />
      <AiStatusBanner />
      {showUpload && editable.length > 0 && (
        <UploadPanel workspaceId={workspace.id} collections={editable} defaultCollectionId={collectionId || undefined} />
      )}
      {(collections.data?.length ?? 0) > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row" role="search">
          <Input
            type="search"
            aria-label="Search by title or file name"
            placeholder="Search by title or file name"
            maxLength={200}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setOffset(0);
            }}
          />
          <Select
            aria-label="Collection"
            value={collectionId}
            onChange={(e) => {
              setOffset(0);
              navigate(e.target.value ? `${pathname}?collection=${e.target.value}` : pathname, { replace: true });
            }}
          >
            <option value="">All collections</option>
            {collections.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          <Select
            aria-label="Status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as DocumentStatus | "");
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            {DOCUMENT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </Select>
        </div>
      )}
      {content}
    </div>
  );
}
