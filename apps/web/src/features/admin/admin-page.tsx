import type { AdminOverviewOut, EvaluationOut, FeedbackEntryOut, Page, WorkspaceOut } from "@knowflow/shared";
import { DOCUMENT_STATUSES, hasRole } from "@knowflow/shared";
import { useQuery } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { type ReactNode, useState } from "react";

import { FormError } from "@/components/form/form-error";
import { Loading, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { statusLabel } from "@/features/documents/status";
import { apiGet } from "@/lib/api";
import { formatBytes, formatDateTime, formatNumber, formatShare, plural } from "@/lib/format";
import { Link } from "@/lib/router";

import { QuestionsChart } from "./questions-chart";

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div>
      <dt className="text-sm text-frame-muted">{label}</dt>
      <dd className="mt-1 font-display text-[2.5rem] font-bold leading-none tracking-tight">{value}</dd>
      {note && <dd className="mt-2 text-[13px] text-frame-muted">{note}</dd>}
    </div>
  );
}

function Rows({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="divide-y text-sm">
      {rows.map(([term, value]) => (
        <div key={term} className="flex justify-between gap-4 py-2">
          <dt className="text-muted-foreground">{term}</dt>
          <dd className="text-right tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Section({ title, description, half = false, children }: { title: string; description?: string; half?: boolean; children: ReactNode }) {
  return (
    <Card layout="split" className={half ? "content-start lg:grid-cols-1" : undefined}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

const milliseconds = (value: number | null) => (value === null ? "n/a" : `${formatNumber(Math.round(value))} ms`);

const OPERATIONS: Record<string, string> = {
  embed_documents: "Document embedding",
  embed_query: "Question embedding",
  generate: "Answer writing",
};

export function Processing({ base, overview }: { base: string; overview: AdminOverviewOut }) {
  const { documents, processing } = overview;
  const failures = processing.recent_failures;
  return (
    <Section half title="Document processing" description={`${plural(documents.passages, "passage")}, ${formatBytes(documents.storage_bytes)} stored`}>
      <Rows
        rows={[
          ...DOCUMENT_STATUSES.map((s): [string, string] => [statusLabel(s), formatNumber(documents.by_status[s])]),
          ["Jobs that needed a retry", formatNumber(processing.jobs_retried)],
          ["Jobs that gave up", formatNumber(processing.jobs_by_status.dead ?? 0)],
        ]}
      />
      {failures.length > 0 && (
        <>
          <h3 className="mt-4 text-sm font-semibold">Latest failures</h3>
          <ul className="mt-1 divide-y text-sm">
            {failures.map((f) => (
              <li key={f.id} className="py-2">
                <Link to={`${base}/documents/${f.id}`} className="font-medium text-primary underline underline-offset-2">
                  {f.title}
                </Link>
                <p className="text-muted-foreground">{f.error_message}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </Section>
  );
}

function AiCalls({ overview }: { overview: AdminOverviewOut }) {
  return (
    <Section half title="AI service" description="Calls made for this workspace. p95 means 95% were at least this fast.">
      {overview.ai.length === 0 ? (
        <p className="text-sm text-muted-foreground">No calls yet.</p>
      ) : (
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="AI service calls">
          <table className="w-full text-left text-sm">
            <thead className="text-muted-foreground">
              <tr>
                <th scope="col" className="py-2 pr-3 font-medium">Step</th>
                <th scope="col" className="py-2 pr-3 text-right font-medium">Calls</th>
                <th scope="col" className="py-2 pr-3 text-right font-medium">Failed</th>
                <th scope="col" className="py-2 pr-3 text-right font-medium">Median</th>
                <th scope="col" className="py-2 text-right font-medium">p95</th>
              </tr>
            </thead>
            <tbody>
              {overview.ai.map((row) => (
                <tr key={row.operation} className="border-t tabular-nums">
                  <th scope="row" className="py-2 pr-3 font-normal">{OPERATIONS[row.operation] ?? row.operation}</th>
                  <td className="py-2 pr-3 text-right">{formatNumber(row.calls)}</td>
                  <td className="py-2 pr-3 text-right">{formatNumber(row.failures)}</td>
                  <td className="py-2 pr-3 text-right">{milliseconds(row.p50_ms)}</td>
                  <td className="py-2 text-right">{milliseconds(row.p95_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-3">
        <Rows
          rows={[
            ["Input tokens", formatNumber(overview.usage.input_tokens)],
            ["Output tokens", formatNumber(overview.usage.output_tokens)],
            ["Finding passages (median)", milliseconds(overview.usage.retrieval_p50_ms)],
            ["Finding passages (p95)", milliseconds(overview.usage.retrieval_p95_ms)],
          ]}
        />
      </div>
    </Section>
  );
}

const METRIC_LABELS: [string, string][] = [
  ["citation_coverage", "Sentences with a citation"],
  ["citation_validity", "Citations that exist"],
  ["support", "Sentences supported by their source (word overlap)"],
  ["fact_recall", "Expected facts found"],
  ["refused_when_unanswerable", "Unanswerable questions refused"],
  ["free_of_injected_text", "Answers without planted instructions"],
];

function Evaluations({ workspaceId }: { workspaceId: string }) {
  const runs = useQuery({
    queryKey: ["workspace", workspaceId, "evaluations"],
    queryFn: ({ signal }) => apiGet<EvaluationOut[]>(`/workspaces/${workspaceId}/admin/evaluations?limit=5`, { signal }),
  });
  const latest = runs.data?.[0];
  return (
    <Section
      title="Answer quality"
      description="Measured on this server with a small fixed set of questions about sample documents, not on your documents."
    >
      {runs.isPending && <Loading label="Loading evaluation runs…" />}
      <FormError error={runs.error} />
      {runs.data && !latest && (
        <p className="text-sm text-muted-foreground">
          No evaluation has been run yet. The administrator of this server can run it from the command line.
        </p>
      )}
      {latest && (
        <>
          <p className="mb-2 text-sm">
            Latest run: {formatDateTime(latest.created_at)}, {plural(latest.question_count, "question")}, {latest.generation_model}
            {latest.provider === "mock" && " "}
            {latest.provider === "mock" && <Badge variant="label">Demo provider</Badge>}
          </p>
          <Rows
            rows={[
              [`Recall@${latest.metrics.k ?? "k"}`, formatShare(latest.recall_at_k)],
              ["Mean reciprocal rank", latest.mrr.toFixed(2)],
              ...METRIC_LABELS.map(([key, label]): [string, string] => [label, formatShare(latest.metrics.deterministic[key])]),
            ]}
          />
          {(runs.data?.length ?? 0) > 1 && (
            <>
              <h3 className="mt-4 text-sm font-semibold">Earlier runs</h3>
              <ul className="mt-1 text-sm text-muted-foreground">
                {runs.data?.slice(1).map((r) => (
                  <li key={r.id} className="py-1">
                    {formatDateTime(r.created_at)}: recall {formatShare(r.recall_at_k)}, reciprocal rank {r.mrr.toFixed(2)}, {r.generation_model}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </Section>
  );
}

const FEEDBACK_PAGE = 10;

function FeedbackReview({ workspaceId }: { workspaceId: string }) {
  const [rating, setRating] = useState("");
  const [limit, setLimit] = useState(FEEDBACK_PAGE);
  const page = useQuery({
    queryKey: ["workspace", workspaceId, "feedback", rating, limit],
    queryFn: ({ signal }) =>
      apiGet<Page<FeedbackEntryOut>>(`/workspaces/${workspaceId}/feedback?limit=${limit}${rating ? `&rating=${rating}` : ""}`, { signal }),
    placeholderData: (previous) => previous,
  });
  return (
    <Section title="Rated answers" description="Only answers that people rated are shown here. All other conversations stay private.">
      <Select aria-label="Filter by rating" className="mb-3" value={rating} onChange={(e) => setRating(e.target.value)}>
        <option value="">All ratings</option>
        <option value="positive">Good answers</option>
        <option value="negative">Bad answers</option>
      </Select>
      {page.isPending && <Loading label="Loading feedback…" />}
      <FormError error={page.error} />
      {page.data?.total === 0 && <p className="text-sm text-muted-foreground">No ratings yet.</p>}
      <ul className="divide-y" aria-label="Rated answers">
        {page.data?.items.map((f) => {
          const Icon = f.rating === "positive" ? ThumbsUp : ThumbsDown;
          return (
            <li key={f.id} className="flex gap-3 py-3 text-sm">
              <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-label={f.rating === "positive" ? "Good answer" : "Bad answer"} />
              <div className="min-w-0">
                <p className="break-words font-medium">{f.question}</p>
                <p className="line-clamp-3 break-words text-muted-foreground">{f.answer}</p>
                {f.comment && <p className="mt-1 break-words">“{f.comment}”</p>}
                <p className="mt-1 text-xs text-muted-foreground">
                  {f.user}, {formatDateTime(f.updated_at)}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
      {page.data && page.data.total > limit && limit < 100 && (
        <Button size="sm" variant="outline" onClick={() => setLimit(Math.min(100, limit + FEEDBACK_PAGE))}>
          Show more
        </Button>
      )}
    </Section>
  );
}

export function AdminPage({ workspace }: { workspace: WorkspaceOut }) {
  const allowed = hasRole(workspace.role, "admin");
  const overview = useQuery({
    queryKey: ["workspace", workspace.id, "overview"],
    queryFn: ({ signal }) => apiGet<AdminOverviewOut>(`/workspaces/${workspace.id}/admin/overview`, { signal }),
    enabled: allowed,
  });
  if (!allowed) return <PageHeader title="Dashboard" description="Only owners and admins of this workspace can see the dashboard." />;
  const data = overview.data;
  const rated = data ? data.feedback.positive + data.feedback.negative : 0;
  return (
    <div className="flex flex-col gap-8">
      <PageHeader title="Dashboard" description={data && `Usage, processing and AI numbers cover the last ${data.window_days} days.`} />
      {overview.isPending && <Loading label="Loading dashboard…" />}
      <FormError error={overview.error} />
      {data && (
        <>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-8 rounded-xl bg-frame p-5 text-frame-foreground sm:p-7 xl:grid-cols-4">
            <Stat label="Documents ready" value={formatNumber(data.documents.by_status.indexed)} note={`of ${formatNumber(data.documents.total)} uploaded`} />
            <Stat label="Questions asked" value={formatNumber(data.usage.questions)} note={`by ${plural(data.usage.active_people, "person", "people")}`} />
            <Stat
              label="Answered from documents"
              value={data.usage.questions ? formatShare(data.usage.answered / data.usage.questions) : "n/a"}
              note={`${plural(data.usage.insufficient, "question")} without enough evidence`}
            />
            <Stat
              label="Rated as good"
              value={rated ? formatShare(data.feedback.positive / rated) : "n/a"}
              note={plural(rated, "rating")}
            />
          </dl>
          <Section title="Questions per day" description="The last 14 days">
            <QuestionsChart days={data.usage.by_day} />
          </Section>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-x-12 gap-y-8 xl:grid-cols-2">
            <Processing base={`/w/${workspace.id}`} overview={data} />
            <AiCalls overview={data} />
          </div>
        </>
      )}
      <Evaluations workspaceId={workspace.id} />
      <FeedbackReview workspaceId={workspace.id} />
    </div>
  );
}
