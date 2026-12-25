import type { ConversationDetailOut, ConversationOut, WorkspaceOut } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, MessageSquareText, Pencil, Plus, SendHorizontal } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { FormError } from "@/components/form/form-error";
import { EmptyState, Loading, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { AiStatusBanner } from "@/features/system/ai-status";
import { useDocuments } from "@/features/documents/api";
import { ApiError, apiDelete, apiGet, apiPatch } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { Link, navigate } from "@/lib/router";
import { cn } from "@/lib/utils";

import { AnswerCard } from "./answer";
import {
  type Ask,
  askErrorHint,
  conversationKey,
  conversationsKey,
  conversationsUrl,
  useAsk,
  useConversation,
  useConversations,
  useStartConversation,
} from "./api";

const HISTORY_STEP = 30;

function History({ workspaceId, currentId }: { workspaceId: string; currentId: string | null }) {
  const [limit, setLimit] = useState(HISTORY_STEP);
  const list = useConversations(workspaceId, limit);
  return (
    <nav aria-label="Conversations" className="flex flex-col gap-2">
      <Button asChild variant="outline" className="mb-2 justify-start">
        <Link to={`/w/${workspaceId}/chat`}>
          <Plus aria-hidden="true" /> New conversation
        </Link>
      </Button>
      {list.isPending && <Loading label="Loading history…" />}
      <FormError error={list.error} />
      {list.data?.total === 0 && <p className="px-3 text-sm text-muted-foreground">Your conversations appear here. Only you can see them.</p>}
      <ul className="flex flex-col gap-0.5">
        {list.data?.items.map((c) => (
          <li key={c.id}>
            <Link
              to={`/w/${workspaceId}/chat/${c.id}`}
              aria-current={c.id === currentId ? "page" : undefined}
              className={cn(
                "block rounded-md px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                c.id === currentId ? "bg-accent font-semibold text-accent-foreground" : "hover:bg-accent/60",
              )}
            >
              <span className="block truncate">{c.title}</span>
              <span className="block text-xs font-normal text-muted-foreground">{formatDate(c.updated_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
      {list.data && list.data.total > limit && limit < 100 && (
        <Button variant="ghost" size="sm" onClick={() => setLimit(Math.min(limit + HISTORY_STEP, 100))}>
          Show older
        </Button>
      )}
    </nav>
  );
}

function ConversationHeader({ workspaceId, conversation }: { workspaceId: string; conversation: ConversationOut }) {
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(conversation.title);
  const url = `${conversationsUrl(workspaceId)}/${conversation.id}`;
  const refreshList = () => client.invalidateQueries({ queryKey: conversationsKey(workspaceId) });
  const rename = useMutation({
    mutationFn: () => apiPatch<ConversationOut>(url, { title }),
    onSuccess: async (updated) => {
      client.setQueryData<ConversationDetailOut>(conversationKey(workspaceId, conversation.id), (current) =>
        current ? { ...current, ...updated } : current,
      );
      setEditing(false);
      await refreshList();
    },
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(url),
    onSuccess: async () => {
      navigate(`/w/${workspaceId}/chat`, { replace: true });
      client.removeQueries({ queryKey: conversationKey(workspaceId, conversation.id) });
      await refreshList();
    },
  });
  return (
    <div className="flex flex-col gap-2 border-b pb-3">
      {editing ? (
        <form
          className="flex gap-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            rename.mutate();
          }}
        >
          <Input aria-label="Conversation title" autoFocus maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <Button type="submit" disabled={!title.trim() || rename.isPending}>
            Save
          </Button>
          <Button variant="ghost" onClick={() => setEditing(false)}>
            Cancel
          </Button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <h1 className="min-w-0 flex-1 basis-60 truncate text-base font-bold tracking-tight" title={conversation.title}>
            {conversation.title}
          </h1>
          <div className="flex flex-wrap items-center gap-1">
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setTitle(conversation.title);
                  setEditing(true);
                }}
              >
                <Pencil aria-hidden="true" /> Rename
              </Button>
              <ConfirmButton size="sm" variant="ghost" question="Delete this conversation?" confirmLabel="Delete" disabled={remove.isPending}
                             onConfirm={() => remove.mutate()}>
                Delete
              </ConfirmButton>
          </div>
        </div>
      )}
      <FormError error={rename.error ?? remove.error} />
    </div>
  );
}

const SLOW_ANSWER_MS = 10_000;

export function Waiting() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_ANSWER_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <Loading
      label={slow ? "Still working. The AI service is slow right now, this can take up to two minutes…" : "Searching your documents and writing an answer…"}
    />
  );
}

function StartHints({ workspace, onPick }: { workspace: WorkspaceOut; onPick: (question: string) => void }) {
  const documents = useDocuments(workspace.id, { status: "indexed", limit: 1 });
  const samples = useQuery({
    queryKey: ["workspace", workspace.id, "sample-questions"],
    queryFn: ({ signal }) => apiGet<{ questions: string[] }>(`/workspaces/${workspace.id}/sample-questions`, { signal }),
    enabled: workspace.is_demo,
    staleTime: Infinity,
  });
  if (documents.data?.total === 0) {
    return (
      <EmptyState icon={<MessageSquareText />} title="No documents are ready yet">
        <p>The assistant only answers from documents you can read. Add one, or wait until processing has finished.</p>
        <Button asChild variant="outline">
          <Link to={`/w/${workspace.id}/documents`}>Go to documents</Link>
        </Button>
      </EmptyState>
    );
  }
  return (
    <section>
      <h2 className="text-xl font-bold tracking-tight">Ask about your documents</h2>
      <p className="mt-1 max-w-xl text-[15px] text-muted-foreground">Every answer lists its sources. If your documents do not contain the answer, the assistant says so.</p>
      {samples.data && samples.data.questions.length > 0 && (
        <ul className="mt-5 divide-y border-y" aria-label="Sample questions">
          {samples.data.questions.map((q) => (
            <li key={q}>
              <Button
                variant="ghost"
                className="h-auto min-h-12 w-full justify-between gap-4 whitespace-normal rounded-none px-1 py-2.5 text-left text-[15px] text-foreground"
                onClick={() => onPick(q)}
              >
                {q}
                <ArrowRight className="text-primary" aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Question({ text }: { text: string }) {
  return (
    <p className="mt-4 whitespace-pre-wrap break-words border-t pt-7 font-display text-xl font-bold leading-snug tracking-tight first:mt-0 first:border-0 first:pt-0">
      <span className="sr-only">You asked: </span>
      {text}
    </p>
  );
}

export function ChatPage({ workspace, conversationId }: { workspace: WorkspaceOut; conversationId: string | null }) {
  const client = useQueryClient();
  const [draft, setDraft] = useState("");
  const conversation = useConversation(workspace.id, conversationId);
  const start = useStartConversation(workspace.id);
  const ask = useAsk(workspace.id);
  const end = useRef<HTMLDivElement>(null);

  const mine = ask.variables?.conversationId === conversationId ? ask.variables : undefined;
  const pending = ask.isPending ? mine : undefined;
  const failed = ask.isError ? mine : undefined;
  const messages = conversation.data?.messages ?? [];
  const busy = ask.isPending || start.isPending;

  const count = messages.length;
  useEffect(() => {
    if (count > 0 || pending) end.current?.scrollIntoView?.({ block: "end" });
  }, [count, pending]);

  async function send(text: string) {
    const question = text.trim();
    if (question.length < 2 || busy) return;
    try {
      const id = conversationId ?? (await start.mutateAsync()).id;
      setDraft("");
      await ask.mutateAsync({ conversationId: id, question });
    } catch {
      // shown below: `start.error` or `ask.error`
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send(draft);
    }
  }

  const missing = conversation.error instanceof ApiError && conversation.error.status === 404;
  return (
    <div className="flex flex-1 flex-col gap-6 lg:-mx-10 lg:-my-9 lg:flex-row lg:gap-0">
      <aside className="lg:w-60 lg:shrink-0 lg:bg-muted">
        <details className="rounded-lg bg-muted px-4 py-3 lg:hidden">
          <summary className="flex list-none items-center justify-between text-sm font-semibold">
            Conversation history <ChevronDown className="size-4" aria-hidden="true" />
          </summary>
          <div className="mt-3">
            <History workspaceId={workspace.id} currentId={conversationId} />
          </div>
        </details>
        <div className="hidden lg:sticky lg:top-0 lg:block lg:max-h-screen lg:overflow-y-auto lg:px-3 lg:py-5">
          <History workspaceId={workspace.id} currentId={conversationId} />
        </div>
      </aside>

      <section aria-label="Conversation" className="mx-auto flex w-full min-w-0 max-w-[60rem] flex-1 flex-col gap-6 lg:px-8 lg:pt-6">
        {conversation.data && conversationId ? (
          <ConversationHeader key={conversationId} workspaceId={workspace.id} conversation={conversation.data} />
        ) : (
          <PageHeader title={missing ? "Conversation not available" : "Assistant"} />
        )}
        <AiStatusBanner />

        {missing && <p className="text-sm text-muted-foreground">It was deleted, or it belongs to someone else.</p>}
        {!missing && <FormError error={conversation.error} />}
        {conversationId && conversation.isPending && <Loading label="Loading conversation…" />}
        {!pending && !failed && messages.length === 0 && (!conversationId || conversation.data) && (
          <StartHints workspace={workspace} onPick={(q) => void send(q)} />
        )}

        <div className="flex flex-col gap-4" aria-live="polite" aria-relevant="additions" data-testid="messages">
          {messages.map((m) =>
            m.role === "user" ? (
              <Question key={m.id} text={m.content} />
            ) : (
              <AnswerCard
                key={m.id}
                message={m}
                feedbackUrl={`${conversationsUrl(workspace.id)}/${conversationId}/messages/${m.id}/feedback`}
                onFeedback={(feedback) =>
                  client.setQueryData<ConversationDetailOut>(conversationKey(workspace.id, conversationId as string), (current) =>
                    current ? { ...current, messages: current.messages.map((x) => (x.id === m.id ? { ...x, feedback } : x)) } : current,
                  )
                }
              />
            ),
          )}
          {pending && (
            <>
              <Question text={pending.question} />
              <Waiting />
            </>
          )}
          {failed && <FailedQuestion ask={failed} error={ask.error} onRetry={() => void send(failed.question)} />}
        </div>
        <FormError error={start.error} />
        <div ref={end} />

        {!missing && (
          <form
            className="sticky bottom-0 -mx-4 -mb-6 mt-auto bg-background px-4 pb-4 pt-2 sm:-mx-6 sm:px-6 lg:mx-0 lg:mb-0 lg:px-0"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              void send(draft);
            }}
          >
            <div className="flex items-end gap-2 rounded-xl border-2 border-primary bg-card p-2 focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2">
              <Textarea
                aria-label="Your question"
                aria-describedby="question-hint"
                placeholder="Ask a question about your documents"
                rows={2}
                maxLength={2000}
                className="max-h-48 resize-none border-0 px-2 py-1 text-base focus-visible:ring-0 sm:text-base"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onKeyDown}
              />
              <Button type="submit" disabled={busy || draft.trim().length < 2} aria-label="Send question" className="w-11 px-0">
                <SendHorizontal aria-hidden="true" />
              </Button>
            </div>
            <p id="question-hint" className="mt-2 text-[13px] text-muted-foreground">
              <span className="max-sm:hidden">Enter sends, Shift+Enter adds a line. </span>Answers can be wrong, so check the sources.
            </p>
          </form>
        )}
      </section>
    </div>
  );
}

function FailedQuestion({ ask, error, onRetry }: { ask: Ask; error: unknown; onRetry: () => void }) {
  const hint = askErrorHint(error);
  return (
    <>
      <Question text={ask.question} />
      <div className="flex flex-col items-start gap-2">
        <FormError error={error} />
        {hint && <p className="text-sm text-muted-foreground">{hint}</p>}
        <Button size="sm" variant="outline" onClick={onRetry}>
          Send again
        </Button>
      </div>
    </>
  );
}
