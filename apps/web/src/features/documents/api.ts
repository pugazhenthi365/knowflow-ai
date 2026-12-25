import type { CollectionOut, DocumentOut, DocumentStatus, Page } from "@knowflow/shared";
import { isProcessing, UPLOAD_EXTENSIONS } from "@knowflow/shared";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { apiGet, apiPost } from "@/lib/api";

export const POLL_MS = 2000;
export const PAGE_SIZE = 25;

export const collectionsKey = (workspaceId: string) => ["workspace", workspaceId, "collections"] as const;
export const documentsKey = (workspaceId: string) => ["workspace", workspaceId, "documents"] as const;
export const documentKey = (workspaceId: string, id: string) => ["workspace", workspaceId, "document", id] as const;

export function useCollections(workspaceId: string) {
  return useQuery({
    queryKey: collectionsKey(workspaceId),
    queryFn: ({ signal }) => apiGet<CollectionOut[]>(`/workspaces/${workspaceId}/collections`, { signal }),
  });
}

export interface DocumentFilter {
  collectionId?: string;
  status?: DocumentStatus | "";
  search?: string;
  offset?: number;
  limit?: number;
}

/** A page of documents; refreshes itself while any of them is still being processed. */
export function useDocuments(workspaceId: string, filter: DocumentFilter = {}) {
  const params = new URLSearchParams({ limit: String(filter.limit ?? PAGE_SIZE), offset: String(filter.offset ?? 0) });
  if (filter.collectionId) params.set("collection_id", filter.collectionId);
  if (filter.status) params.set("status", filter.status);
  if (filter.search) params.set("q", filter.search);
  const query = params.toString();
  return useQuery({
    queryKey: [...documentsKey(workspaceId), query],
    queryFn: ({ signal }) => apiGet<Page<DocumentOut>>(`/workspaces/${workspaceId}/documents?${query}`, { signal }),
    refetchInterval: (q) => (q.state.data?.items.some((d) => isProcessing(d.status)) ? POLL_MS : false),
    placeholderData: (previous) => previous,
  });
}

export function useRefreshDocuments(workspaceId: string) {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: documentsKey(workspaceId) }),
      client.invalidateQueries({ queryKey: collectionsKey(workspaceId) }),
    ]);
}

export function uploadDocument(workspaceId: string, collectionId: string, file: File): Promise<DocumentOut> {
  const form = new FormData();
  form.append("file", file);
  return apiPost<DocumentOut>(`/workspaces/${workspaceId}/collections/${collectionId}/documents`, form);
}

/** A quick check for instant feedback. The API decides, by looking at the file's content. */
export function fileProblem(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!UPLOAD_EXTENSIONS.some((ext) => name.endsWith(ext))) return "Only PDF, DOCX, TXT and Markdown files are supported.";
  if (file.size === 0) return "This file is empty.";
  return null;
}
