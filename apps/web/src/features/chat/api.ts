import type { AskOut, ConversationDetailOut, ConversationOut, Page } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiGet, apiPost } from "@/lib/api";
import { navigate } from "@/lib/router";

export const conversationsKey = (workspaceId: string) => ["workspace", workspaceId, "conversations"] as const;
export const conversationKey = (workspaceId: string, id: string) => ["workspace", workspaceId, "conversation", id] as const;
export const conversationsUrl = (workspaceId: string) => `/workspaces/${workspaceId}/conversations`;

export function useConversations(workspaceId: string, limit: number) {
  return useQuery({
    queryKey: [...conversationsKey(workspaceId), limit],
    queryFn: ({ signal }) => apiGet<Page<ConversationOut>>(`${conversationsUrl(workspaceId)}?limit=${limit}`, { signal }),
    placeholderData: (previous) => previous,
  });
}

export function useConversation(workspaceId: string, id: string | null) {
  return useQuery({
    queryKey: conversationKey(workspaceId, id ?? ""),
    queryFn: ({ signal }) => apiGet<ConversationDetailOut>(`${conversationsUrl(workspaceId)}/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export interface Ask {
  conversationId: string;
  question: string;
}

/** Sends a question. The server stores question and answer together, so a failure leaves no trace. */
export function useAsk(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ conversationId, question }: Ask) =>
      apiPost<AskOut>(`${conversationsUrl(workspaceId)}/${conversationId}/messages`, { question }),
    onSuccess: async ({ conversation, question, answer }) => {
      const key = conversationKey(workspaceId, conversation.id);
      await client.cancelQueries({ queryKey: key });
      client.setQueryData<ConversationDetailOut>(key, (current) => ({
        ...conversation,
        messages: [...(current?.messages ?? []), question, answer],
      }));
      await client.invalidateQueries({ queryKey: conversationsKey(workspaceId) });
    },
  });
}

export function useStartConversation(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<ConversationOut>(conversationsUrl(workspaceId), {}),
    onSuccess: (created) => {
      client.setQueryData<ConversationDetailOut>(conversationKey(workspaceId, created.id), { ...created, messages: [] });
      navigate(`/w/${workspaceId}/chat/${created.id}`, { replace: true });
    },
  });
}

/** AI problems are worth explaining; everything else uses the server's own message. */
export function askErrorHint(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code === "AI_NOT_CONFIGURED") return "The administrator of this server needs to add a Gemini API key.";
  if (error.code === "RATE_LIMITED") return "You have reached the hourly limit for questions.";
  if (error.code.startsWith("AI_") || error.code === "NETWORK_ERROR") return "Your question was not lost. You can send it again.";
  return null;
}
