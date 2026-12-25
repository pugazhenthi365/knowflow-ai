import type { ChatMessageOut, CitationOut, FeedbackOut, FeedbackRating } from "@knowflow/shared";
import { useMutation } from "@tanstack/react-query";
import { SearchX, ThumbsDown, ThumbsUp } from "lucide-react";
import { type FormEvent, type ReactNode, useId, useState } from "react";

import { FormError } from "@/components/form/form-error";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { apiDelete, apiPut } from "@/lib/api";
import { Link } from "@/lib/router";
import { cn } from "@/lib/utils";

/** Where a citation points, in words: "page 2", "section Leave", or both. */
export function citationPlace(c: CitationOut): string {
  return [c.page_number ? `page ${c.page_number}` : null, c.section ? `section “${c.section}”` : null].filter(Boolean).join(", ");
}

/** Splits "text [1] more" into text and citation markers. The model's text is only ever shown as text. */
export function splitCitations(text: string): (string | number)[] {
  return text
    .split(/(\[\d{1,2}\])/)
    .filter(Boolean)
    .map((part) => (/^\[\d{1,2}\]$/.test(part) ? Number(part.slice(1, -1)) : part));
}

function AnswerText({ message, onCite }: { message: ChatMessageOut; onCite: (number: number) => void }) {
  const known = new Map(message.citations.map((c) => [c.number, c]));
  const parts: ReactNode[] = splitCitations(message.content).map((part, i) => {
    const citation = typeof part === "number" ? known.get(part) : undefined;
    if (typeof part === "string") return part;
    if (!citation) return `[${part}]`;
    return (
      <button
        key={i}
        type="button"
        onClick={() => onCite(part as number)}
        aria-label={`Source ${part}: ${citation.document_title}${citationPlace(citation) ? `, ${citationPlace(citation)}` : ""}`}
        className="relative -top-px mx-0.5 inline-flex h-[22px] min-w-[22px] items-center justify-center rounded bg-mark px-1 align-baseline text-xs font-bold text-foreground hover:bg-primary hover:text-primary-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {part}
      </button>
    );
  });
  return <p className="max-w-prose whitespace-pre-wrap break-words text-base leading-[1.7]">{parts}</p>;
}

function Source({ citation, id, active }: { citation: CitationOut; id: string; active: boolean }) {
  const place = citationPlace(citation);
  return (
    <li
      id={id}
      tabIndex={-1}
      data-testid={`source-${citation.number}`}
      className={cn("rounded-lg bg-muted p-3.5 text-sm outline-none transition-colors", active && "bg-signal ring-2 ring-primary")}
    >
      <p className="font-semibold leading-snug">
        <span className="mr-2 inline-flex size-5 items-center justify-center rounded bg-mark text-xs font-bold text-foreground">{citation.number}</span>
        <Link to={citation.links.app} className="text-primary underline underline-offset-2">
          {citation.document_title}
        </Link>
        {place && <span className="font-normal text-muted-foreground"> · {place}</span>}
      </p>
      <blockquote className="mt-2 line-clamp-5 leading-relaxed text-muted-foreground">{citation.excerpt}</blockquote>
      {!citation.links.passage && (
        <p className="mt-1 text-xs text-muted-foreground">The document was processed again since this answer.</p>
      )}
    </li>
  );
}

function FeedbackControls({ url, message, onChange }: {
  url: string;
  message: ChatMessageOut;
  onChange: (feedback: FeedbackOut | null) => void;
}) {
  const commentId = useId();
  const saved = message.feedback;
  const [open, setOpen] = useState(false);
  const [comment, setComment] = useState(saved?.comment ?? "");
  const save = useMutation({
    mutationFn: (f: FeedbackOut) => apiPut<FeedbackOut>(url, f),
    onSuccess: (result) => onChange(result),
  });
  const clear = useMutation({
    mutationFn: () => apiDelete(url),
    onSuccess: () => {
      setOpen(false);
      setComment("");
      onChange(null);
    },
  });
  const busy = save.isPending || clear.isPending;

  function rate(rating: FeedbackRating) {
    if (saved?.rating === rating) return clear.mutate();
    setOpen(true);
    save.mutate({ rating, comment: comment.trim() || null });
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1" role="group" aria-label="Rate this answer">
        {(["positive", "negative"] as const).map((rating) => {
          const Icon = rating === "positive" ? ThumbsUp : ThumbsDown;
          const pressed = saved?.rating === rating;
          return (
            <Button
              key={rating}
              size="sm"
              variant="ghost"
              disabled={busy}
              aria-pressed={pressed}
              aria-label={rating === "positive" ? "Good answer" : "Bad answer"}
              onClick={() => rate(rating)}
              className={cn(pressed && "bg-accent text-accent-foreground")}
            >
              <Icon aria-hidden="true" />
            </Button>
          );
        })}
        {saved && <span className="text-xs text-muted-foreground">Thanks. Workspace admins can see rated answers.</span>}
      </div>
      {saved && open && (
        <form
          className="flex flex-col gap-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate({ rating: saved.rating, comment: comment.trim() || null }, { onSuccess: () => setOpen(false) });
          }}
        >
          <Label htmlFor={commentId}>What was good or wrong? (optional)</Label>
          <Textarea id={commentId} rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={busy || !comment.trim()}>
              Save comment
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
              Close
            </Button>
          </div>
        </form>
      )}
      {saved?.comment && !open && <p className="text-xs text-muted-foreground">Your comment: {saved.comment}</p>}
      <FormError error={save.error ?? clear.error} />
    </div>
  );
}

export function AnswerCard({ message, feedbackUrl, onFeedback }: {
  message: ChatMessageOut;
  feedbackUrl: string;
  onFeedback: (feedback: FeedbackOut | null) => void;
}) {
  const [active, setActive] = useState<number | null>(null);
  const sourceId = (number: number) => `source-${message.id}-${number}`;

  function showSource(number: number) {
    setActive(number);
    const element = document.getElementById(sourceId(number));
    element?.focus({ preventScroll: true });
    element?.scrollIntoView?.({ block: "nearest" });
  }

  const noAnswer = message.outcome === "insufficient" || message.withheld;
  return (
    <article aria-label="Answer" className="grid items-start gap-x-8 gap-y-5 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="flex min-w-0 flex-col gap-3">
      {noAnswer ? (
        <p className="flex max-w-prose gap-2.5 text-base leading-[1.7]">
          <SearchX className="mt-1 size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
          {message.content}
        </p>
      ) : (
        <AnswerText message={message} onCite={showSource} />
      )}
        {!message.withheld && message.outcome && <FeedbackControls url={feedbackUrl} message={message} onChange={onFeedback} />}
      </div>
      {message.citations.length > 0 && (
        <section aria-label="Sources">
          <h3 className="mb-2 font-sans text-[13px] font-semibold text-muted-foreground">Sources</h3>
          <ol className="flex flex-col gap-2">
            {message.citations.map((c) => (
              <Source key={c.number} citation={c} id={sourceId(c.number)} active={active === c.number} />
            ))}
          </ol>
        </section>
      )}
    </article>
  );
}
