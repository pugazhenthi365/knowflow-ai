import type { LivenessResponse, ReadinessResponse } from "@knowflow/shared";
import { useQuery } from "@tanstack/react-query";

import { apiGet } from "@/lib/api";

export const systemQueryKeys = {
  liveness: ["system", "liveness"] as const,
  readiness: ["system", "readiness"] as const,
};

export function useLiveness() {
  return useQuery({
    queryKey: systemQueryKeys.liveness,
    queryFn: ({ signal }) => apiGet<LivenessResponse>("/health", { signal }),
  });
}

export function useReadiness() {
  return useQuery({
    queryKey: systemQueryKeys.readiness,
    // 503 means "degraded" and still carries the per-check report.
    queryFn: ({ signal }) => apiGet<ReadinessResponse>("/health/ready", { signal, acceptStatuses: [503] }),
    refetchInterval: 30_000,
  });
}
