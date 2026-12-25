import type { ChatMessageOut, CitationOut, WorkspaceOut } from "@knowflow/shared";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { bodyOf, json, renderWithQuery, stubApi } from "@/test/render";

import { AnswerCard, splitCitations } from "./answer";
import { ChatPage, Waiting } from "./chat-page";

const workspace: WorkspaceOut = {
  id: "w1", name: "Acme", slug: "acme", role: "owner", member_count: 1, is_demo: true, created_at: "2026-01-01T00:00:00Z",
};
const citation: CitationOut = {
  number: 1, document_id: "d1", document_title: "Guide", chunk_id: "p1", page_number: 2, section: null,
  excerpt: "A full charge takes 90 minutes.", similarity: 0.8,
  links: { app: "/w/w1/documents/d1?passage=p1", document: "/api/d", passage: "/api/p", download: "/api/c" },
};
const answer: ChatMessageOut = {
  id: "m2", role: "assistant", content: "It takes 90 minutes [1]. Not a source [7].", citations: [citation], outcome: "answered",
  model: "m", withheld: false, feedback: null, created_at: "2026-01-01T00:00:00Z",
};
const question: ChatMessageOut = { ...answer, id: "m1", role: "user", content: "How long?", citations: [], outcome: null };
const conversation = { id: "k1", title: "How long?", created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" };
const base = "/api/workspaces/w1/conversations";

const common = {
  "GET /api/ai/status": () => json(200, { mode: "live", provider: "gemini", generation_model: "g", embedding_model: "e" }),
  [`GET ${base}?limit=30`]: () => json(200, { total: 0, items: [] }),
  "GET /api/workspaces/w1/documents?limit=1&offset=0&status=indexed": () => json(200, { total: 1, items: [] }),
  "GET /api/workspaces/w1/sample-questions": () => json(200, { questions: ["What is the payload?"] }),
};

beforeEach(() => window.history.replaceState(null, "", "/w/w1/chat"));
afterEach(() => vi.unstubAllGlobals());

describe("answers", () => {
  it("splits citation markers from text", () => {
    expect(splitCitations("A [1][2]. B [x]")).toEqual(["A ", 1, 2, ". B [x]"]);
  });

  it("turns known citations into buttons that lead to the source", () => {
    renderWithQuery(<AnswerCard message={answer} feedbackUrl="/f" onFeedback={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Source 1: Guide, page 2" }));
    expect(screen.getByTestId("source-1")).toHaveFocus();
    expect(screen.getByRole("link", { name: "Guide" })).toHaveAttribute("href", "/w/w1/documents/d1?passage=p1");
    expect(screen.queryByRole("button", { name: /Source 7/ })).not.toBeInTheDocument();
  });

  it("never renders model output as HTML", () => {
    const content = '<img src=x onerror="alert(1)"> [1]';
    const { container } = renderWithQuery(
      <AnswerCard message={{ ...answer, content }} feedbackUrl="/f" onFeedback={() => undefined} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
  });

  it("saves a rating and removes it when clicked again", async () => {
    const onFeedback = vi.fn();
    const fetchMock = stubApi({
      "PUT /api/f": () => json(200, { rating: "positive", comment: null }),
      "DELETE /api/f": () => json(204, null),
    });
    const { unmount } = renderWithQuery(<AnswerCard message={answer} feedbackUrl="/f" onFeedback={onFeedback} />);
    fireEvent.click(screen.getByRole("button", { name: "Good answer" }));
    await waitFor(() => expect(onFeedback).toHaveBeenCalledWith({ rating: "positive", comment: null }));
    expect(bodyOf(fetchMock, "PUT /api/f")).toEqual({ rating: "positive", comment: null });
    unmount();

    renderWithQuery(
      <AnswerCard message={{ ...answer, feedback: { rating: "positive", comment: null } }} feedbackUrl="/f" onFeedback={onFeedback} />,
    );
    const pressed = screen.getByRole("button", { name: "Good answer" });
    expect(pressed).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(pressed);
    await waitFor(() => expect(onFeedback).toHaveBeenLastCalledWith(null));
  });
});

describe("ChatPage", () => {
  it("starts a conversation from a sample question", async () => {
    const fetchMock = stubApi({
      ...common,
      [`POST ${base}`]: () => json(201, conversation),
      [`POST ${base}/k1/messages`]: () => json(201, { conversation, question, answer }),
    });
    renderWithQuery(<ChatPage workspace={workspace} conversationId={null} />);
    fireEvent.click(await screen.findByRole("button", { name: "What is the payload?" }));
    await waitFor(() => expect(window.location.pathname).toBe("/w/w1/chat/k1"));
    await waitFor(() => expect(bodyOf(fetchMock, `POST ${base}/k1/messages`)).toEqual({ question: "What is the payload?" }));
  });

  it("shows an answer after Enter and keeps the question when the AI fails", async () => {
    let fail = true;
    stubApi({
      ...common,
      [`GET ${base}/k1`]: () => json(200, { ...conversation, messages: [] }),
      [`POST ${base}/k1/messages`]: () =>
        fail
          ? json(503, { error: { code: "AI_NOT_CONFIGURED", message: "The AI service is not configured on this server.", request_id: "r" } })
          : json(201, { conversation, question, answer }),
    });
    renderWithQuery(<ChatPage workspace={workspace} conversationId="k1" />);
    await screen.findByRole("heading", { level: 1, name: "How long?" });
    const input = screen.getByLabelText("Your question");
    fireEvent.change(input, { target: { value: "Payload please" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(input).toHaveValue("Payload please");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText("The AI service is not configured on this server.")).toBeInTheDocument();
    expect(screen.getByText(/needs to add a Gemini API key/)).toBeInTheDocument();
    expect(screen.getByText("Payload please")).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Send again" }));
    expect(await screen.findByRole("article", { name: "Answer" })).toHaveTextContent("90 minutes");
    expect(screen.queryByText("Payload please")).not.toBeInTheDocument();
  });

  it("shows withheld and insufficient answers without sources", async () => {
    stubApi({
      ...common,
      [`GET ${base}/k1`]: () =>
        json(200, {
          ...conversation,
          messages: [question, { ...answer, content: "This answer is hidden.", citations: [], withheld: true }],
        }),
    });
    renderWithQuery(<ChatPage workspace={workspace} conversationId="k1" />);
    expect(await screen.findByText("This answer is hidden.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Sources" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Good answer" })).not.toBeInTheDocument();
  });

  it("does not reveal whether someone else's conversation exists", async () => {
    stubApi({
      ...common,
      [`GET ${base}/k9`]: () => json(404, { error: { code: "CONVERSATION_NOT_FOUND", message: "Conversation not found.", request_id: "r" } }),
    });
    renderWithQuery(<ChatPage workspace={workspace} conversationId="k9" />);
    expect(await screen.findByText("Conversation not available")).toBeInTheDocument();
    expect(screen.queryByLabelText("Your question")).not.toBeInTheDocument();
  });

  it.each([
    ["demo", "Demo mode."],
    ["unavailable", "The AI service is not configured."],
  ])("says so when the AI is in %s mode", async (mode, message) => {
    stubApi({
      ...common,
      "GET /api/ai/status": () => json(200, { mode, provider: "p", generation_model: "g", embedding_model: "e" }),
    });
    renderWithQuery(<ChatPage workspace={workspace} conversationId={null} />);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });
});

describe("greetings and slow answers", () => {
  it("shows a greeting without sources or rating buttons", () => {
    renderWithQuery(<AnswerCard message={{ ...answer, content: "Hello! Ask me.", citations: [], outcome: null }} feedbackUrl="/f" onFeedback={vi.fn()} />);
    expect(screen.getByText("Hello! Ask me.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Rate this answer" })).not.toBeInTheDocument();
  });

  it("explains a long wait", () => {
    vi.useFakeTimers();
    try {
      render(<Waiting />);
      expect(screen.getByRole("status")).toHaveTextContent("Searching your documents");
      act(() => void vi.advanceTimersByTime(10_000));
      expect(screen.getByRole("status")).toHaveTextContent("Still working");
    } finally {
      vi.useRealTimers();
    }
  });
});
