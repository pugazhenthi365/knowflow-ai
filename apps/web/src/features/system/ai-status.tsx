import type { AiStatusOut } from "@knowflow/shared";
import { useQuery } from "@tanstack/react-query";

import { Alert } from "@/components/ui/alert";
import { apiGet } from "@/lib/api";

export function useAiStatus() {
  return useQuery({
    queryKey: ["ai-status"],
    queryFn: ({ signal }) => apiGet<AiStatusOut>("/ai/status", { signal }),
    staleTime: 60_000,
  });
}

/** Says plainly when answers do not come from the real AI service. Shows nothing when they do. */
export function AiStatusBanner() {
  const { data } = useAiStatus();
  if (data?.mode === "demo") {
    return (
      <Alert variant="warning">
        <strong>Demo mode.</strong> No AI model is connected. Answers are sentences copied from your documents by a simple
        built-in stand-in, so expect less than from the real assistant.
      </Alert>
    );
  }
  if (data?.mode === "unavailable") {
    return (
      <Alert variant="warning">
        <strong>The AI service is not configured.</strong> Questions and document processing will fail until the
        administrator of this server adds a Gemini API key.
      </Alert>
    );
  }
  return null;
}
