import type { SessionOut } from "@knowflow/shared";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiGet } from "@/lib/api";

export const sessionKey = ["session"] as const;

/** The signed-in user and their workspaces, or null when signed out. */
export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: async ({ signal }) => {
      try {
        return await apiGet<SessionOut>("/auth/session", { signal });
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
    staleTime: 30_000,
  });
}

/** Re-read the session (after creating, joining or leaving a workspace, verifying email...). */
export function useRefreshSession() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: sessionKey });
}
