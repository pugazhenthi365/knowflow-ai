import type { CollectionOut, DocumentOut, WorkspaceOut } from "@knowflow/shared";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { json, renderWithQuery, stubApi } from "@/test/render";

import { fileProblem } from "./api";
import { DocumentPage } from "./document-page";
import { LibraryPage } from "./library-page";
import { UploadPanel } from "./upload-panel";

const workspace: WorkspaceOut = {
  id: "w1", name: "Acme", slug: "acme", role: "owner", member_count: 1, is_demo: false, created_at: "2026-01-01T00:00:00Z",
};
const collection: CollectionOut = {
  id: "c1", name: "HR", description: null, access: "manager", document_count: 1, created_at: "2026-01-01T00:00:00Z",
};
const doc: DocumentOut = {
  id: "d1", collection_id: "c1", collection_name: "HR", title: "Handbook", original_filename: "handbook.pdf",
  content_type: "application/pdf", size_bytes: 2048, status: "indexed", error_message: null, page_count: 2, chunk_count: 2,
  uploaded_by: "Ada", created_at: "2026-01-02T00:00:00Z", indexed_at: "2026-01-02T00:01:00Z",
};
const live = () => json(200, { mode: "live", provider: "gemini", generation_model: "g", embedding_model: "e" });
const LIST = "GET /api/workspaces/w1/documents?limit=25&offset=0";

beforeEach(() => window.history.replaceState(null, "", "/w/w1/documents"));
afterEach(() => vi.unstubAllGlobals());

describe("LibraryPage", () => {
  it("lists documents with their status and the reason for a failure", async () => {
    stubApi({
      "GET /api/ai/status": live,
      "GET /api/workspaces/w1/collections": () => json(200, [collection]),
      [LIST]: () =>
        json(200, { total: 2, items: [doc, { ...doc, id: "d2", title: "Scan", status: "failed", error_message: "No text was found." }] }),
    });
    renderWithQuery(<LibraryPage workspace={workspace} />);
    const list = await screen.findByRole("list", { name: "Documents" });
    expect(within(list).getByRole("link", { name: "Handbook" })).toHaveAttribute("href", "/w/w1/documents/d1");
    expect(within(list).getByText("Ready")).toBeInTheDocument();
    expect(within(list).getByText("No text was found.")).toBeInTheDocument();
    expect(screen.queryByText(/Demo mode/)).not.toBeInTheDocument();
  });

  it("offers no upload to people who can only view", async () => {
    stubApi({
      "GET /api/ai/status": live,
      "GET /api/workspaces/w1/collections": () => json(200, [{ ...collection, access: "viewer" }]),
      [LIST]: () => json(200, { total: 0, items: [] }),
    });
    renderWithQuery(<LibraryPage workspace={{ ...workspace, role: "member" }} />);
    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload" })).not.toBeInTheDocument();
  });

  it("filters by collection through the address", async () => {
    const fetchMock = stubApi({
      "GET /api/ai/status": live,
      "GET /api/workspaces/w1/collections": () => json(200, [collection]),
      [LIST]: () => json(200, { total: 1, items: [doc] }),
      [`${LIST}&collection_id=c1`]: () => json(200, { total: 0, items: [] }),
    });
    renderWithQuery(<LibraryPage workspace={workspace} />);
    await screen.findByRole("list", { name: "Documents" });
    fireEvent.change(screen.getByLabelText("Collection"), { target: { value: "c1" } });
    expect(await screen.findByText("No documents match")).toBeInTheDocument();
    expect(window.location.search).toBe("?collection=c1");
    expect(fetchMock).toHaveBeenCalled();
  });
});

describe("UploadPanel", () => {
  it("checks files before sending them", () => {
    expect(fileProblem(new File(["x"], "a.PDF"))).toBeNull();
    expect(fileProblem(new File(["x"], "a.exe"))).toMatch(/Only PDF/);
    expect(fileProblem(new File([], "a.txt"))).toMatch(/empty/);
  });

  it("uploads as a form and follows processing to the end", async () => {
    let polls = 0;
    const fetchMock = stubApi({
      "POST /api/workspaces/w1/collections/c1/documents": () => json(202, { ...doc, status: "queued" }),
      "GET /api/workspaces/w1/documents/d1": () => {
        polls += 1;
        return json(200, { ...doc, status: polls > 1 ? "indexed" : "processing" });
      },
    });
    renderWithQuery(<UploadPanel workspaceId="w1" collections={[collection]} />);
    fireEvent.change(screen.getByTestId("file-input"), {
      target: { files: [new File(["text"], "handbook.pdf"), new File(["x"], "tool.exe")] },
    });
    const rejected = await screen.findByTestId("upload-tool.exe");
    expect(within(rejected).getByText("Failed")).toBeInTheDocument();
    const row = screen.getByTestId("upload-handbook.pdf");
    await waitFor(() => expect(within(row).getByText("Ready")).toBeInTheDocument(), { timeout: 5000 });
    const upload = fetchMock.mock.calls.filter(([, init]) => (init as RequestInit).method === "POST");
    expect(upload).toHaveLength(1);
    const init = upload[0]?.[1] as RequestInit;
    expect(init.body).toBeInstanceOf(FormData);
    // The browser must set the multipart boundary itself.
    expect(init.headers).not.toHaveProperty("Content-Type");
    expect(init.headers).toHaveProperty("X-CSRF-Token", "test.token");
  }, 10_000);

  it("shows the server's reason when it refuses a file", async () => {
    stubApi({
      "POST /api/workspaces/w1/collections/c1/documents": () =>
        json(409, { error: { code: "DUPLICATE_DOCUMENT", message: "This file is already in the collection.", request_id: "r" } }),
    });
    renderWithQuery(<UploadPanel workspaceId="w1" collections={[collection]} />);
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [new File(["x"], "a.txt")] } });
    expect(await screen.findByText("This file is already in the collection.")).toBeInTheDocument();
  });
});

describe("DocumentPage", () => {
  const passage = (id: string, index: number) => ({ id, index, page_number: index + 1, section: null, text: `Text ${index}` });
  const routes = {
    "GET /api/workspaces/w1/collections": () => json(200, [collection]),
    "GET /api/workspaces/w1/documents/d1": () => json(200, doc),
  };

  it("opens the part of the document that contains the cited passage and marks it", async () => {
    window.history.replaceState(null, "", "/w/w1/documents/d1?passage=p45");
    stubApi({
      ...routes,
      "GET /api/workspaces/w1/documents/d1/passages/p45": () => json(200, passage("p45", 45)),
      "GET /api/workspaces/w1/documents/d1/passages?limit=20&offset=40": () =>
        json(200, { total: 50, items: [passage("p44", 44), passage("p45", 45)] }),
    });
    renderWithQuery(<DocumentPage workspace={workspace} documentId="d1" />);
    const cited = await screen.findByTestId("cited-passage");
    expect(cited).toHaveTextContent("Page 46 · Cited passage");
    expect(cited).toHaveFocus();
    expect(screen.getByText("Part 3 of 3")).toBeInTheDocument();
  });

  it("explains when the cited passage was replaced", async () => {
    window.history.replaceState(null, "", "/w/w1/documents/d1?passage=old");
    stubApi({
      ...routes,
      "GET /api/workspaces/w1/documents/d1/passages/old": () =>
        json(404, { error: { code: "CHUNK_NOT_FOUND", message: "Passage not found.", request_id: "r" } }),
      "GET /api/workspaces/w1/documents/d1/passages?limit=20&offset=0": () => json(200, { total: 1, items: [passage("p0", 0)] }),
    });
    renderWithQuery(<DocumentPage workspace={workspace} documentId="d1" />);
    expect(await screen.findByText(/no longer exists because this document was processed again/)).toBeInTheDocument();
    expect(await screen.findByText("Text 0")).toBeInTheDocument();
  });

  it("asks before deleting", async () => {
    const remove = vi.fn(() => json(204, null));
    stubApi({
      ...routes,
      "GET /api/workspaces/w1/documents/d1/passages?limit=20&offset=0": () => json(200, { total: 0, items: [] }),
      "DELETE /api/workspaces/w1/documents/d1": remove,
    });
    renderWithQuery(<DocumentPage workspace={workspace} documentId="d1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete document" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(remove).toHaveBeenCalledOnce());
    await waitFor(() => expect(window.location.pathname).toBe("/w/w1/documents"));
  });
});
