import type { WorkspaceOut } from "@knowflow/shared";
import { hasRole } from "@knowflow/shared";
import { MessageSquareText } from "lucide-react";

import { FormError } from "@/components/form/form-error";
import { PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useCollections, useDocuments } from "@/features/documents/api";
import { DocumentRows } from "@/features/documents/document-rows";
import { AiStatusBanner } from "@/features/system/ai-status";
import { plural } from "@/lib/format";
import { Link } from "@/lib/router";

import { RoleBadge } from "./workspace-pages";

function Fact({ title, text, to, action }: { title: string; text: string; to: string; action: string }) {
  return (
    <div className="border-t py-5">
      <h2 className="font-bold tracking-tight">{title}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{text}</p>
      <Link to={to} className="mt-2 inline-block text-sm font-semibold text-primary underline underline-offset-4 hover:decoration-2">
        {action}
      </Link>
    </div>
  );
}

const LATEST = 5;

export function WorkspaceHomePage({ workspace: w }: { workspace: WorkspaceOut }) {
  const base = `/w/${w.id}`;
  const isAdmin = hasRole(w.role, "admin");
  const collections = useCollections(w.id);
  const all = useDocuments(w.id, { limit: 100 });
  const items = all.data?.items ?? [];
  const ready = items.filter((d) => d.status === "indexed").length;
  const failed = items.filter((d) => d.status === "failed").length;
  const waiting = items.length - ready - failed;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={w.name}
        description={
          w.is_demo &&
          "This is your private demo workspace. The documents describe a fictional company, so you can try everything safely."
        }
        actions={<RoleBadge role={w.role} />}
      />
      <AiStatusBanner />
      {waiting > 0 && (
        <Alert data-testid="processing-progress">
          Processing documents: {ready} of {items.length} ready. You can ask questions about the ones that are ready.
        </Alert>
      )}
      <FormError error={collections.error ?? all.error} />
      <section className="flex flex-col items-start gap-6 rounded-xl bg-frame p-6 text-frame-foreground sm:flex-row sm:items-center sm:justify-between sm:p-8">
        <div className="min-w-0">
          <h2 className="text-2xl font-bold leading-tight tracking-tight text-balance">What do you need to know?</h2>
          <p className="mt-2 max-w-md text-[15px] leading-relaxed text-frame-muted">
            Ask in your own words. You get an answer with the document and page it came from.
          </p>
        </div>
        <Button asChild variant="mark" size="lg" className="shrink-0">
          <Link to={`${base}/chat`}>
            <MessageSquareText aria-hidden="true" /> Ask a question
          </Link>
        </Button>
      </section>
      <div className="mt-2 grid grid-cols-[minmax(0,1fr)] gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1fr)_16rem]">
        <section aria-labelledby="home-documents">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 pb-3">
            <h2 id="home-documents" className="text-lg font-bold tracking-tight">Documents</h2>
            <p className="text-sm text-muted-foreground">
              {all.data
                ? all.data.total === 0
                  ? "No documents yet."
                  : `${plural(all.data.total, "document")} you can read${failed ? `, ${failed} failed to process` : ""}.`
                : "Loading…"}
            </p>
          </div>
          {items.length > 0 && <DocumentRows base={base} documents={items.slice(0, LATEST)} label="Latest documents" />}
          <Link to={`${base}/documents`} className="mt-4 inline-block text-sm font-semibold text-primary underline underline-offset-4 hover:decoration-2">
            Open documents
          </Link>
        </section>
        <div className="border-b lg:mt-1">
          <Fact
            title="Collections"
            text={collections.data ? `${plural(collections.data.length, "collection")} you can open.` : "Loading…"}
            to={`${base}/collections`}
            action={isAdmin ? "Manage collections" : "View collections"}
          />
          <Fact
            title="People"
            text={`${plural(w.member_count, "person has", "people have")} access to this workspace.`}
            to={`${base}/settings`}
            action={isAdmin ? "Manage members" : "View members"}
          />
        </div>
      </div>
    </div>
  );
}
