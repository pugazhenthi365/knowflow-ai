import { type CheckResult, READINESS_CHECK_LABELS, type ReadinessResponse } from "@knowflow/shared";
import { CircleAlert, CircleCheck, LoaderCircle, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api";

import { useLiveness, useReadiness } from "./use-system-status";

function CheckRow({ name, check }: { name: keyof ReadinessResponse["checks"]; check: CheckResult }) {
  const ok = check.status === "ok";
  return (
    <li className="flex items-start justify-between gap-4 py-3" data-testid={`check-${name}`}>
      <div className="flex items-start gap-3">
        {ok ? (
          <CircleCheck className="mt-0.5 size-5 text-success" aria-hidden="true" />
        ) : (
          <CircleAlert className="mt-0.5 size-5 text-destructive" aria-hidden="true" />
        )}
        <div>
          <p className="text-sm font-medium">{READINESS_CHECK_LABELS[name]}</p>
          {check.detail && <p className="text-sm text-muted-foreground">{check.detail}</p>}
        </div>
      </div>
      <Badge variant={ok ? "success" : "destructive"}>{ok ? "Operational" : "Problem"}</Badge>
    </li>
  );
}

function describeError(error: unknown): { message: string; requestId: string | null } {
  if (error instanceof ApiError) return { message: error.message, requestId: error.requestId };
  return { message: "Unexpected error while checking the system status.", requestId: null };
}

export function SystemStatus() {
  const readiness = useReadiness();
  const liveness = useLiveness();
  const data = readiness.data;

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
        <div className="flex flex-col gap-1.5">
          <CardTitle>System status</CardTitle>
          <CardDescription>
            API, database and vector search readiness
            {liveness.data && ` · API version ${liveness.data.version}`}
          </CardDescription>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void readiness.refetch();
            void liveness.refetch();
          }}
          disabled={readiness.isFetching}
        >
          <RefreshCw className={readiness.isFetching ? "animate-spin" : undefined} aria-hidden="true" />
          Refresh
        </Button>
      </CardHeader>
      <CardContent>
        <div aria-live="polite">
          {readiness.isPending && (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
              <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
              Checking services…
            </p>
          )}

          {readiness.isError && (
            <div role="alert" className="rounded-lg bg-destructive-soft p-4 text-sm">
              <p className="font-medium text-destructive">{describeError(readiness.error).message}</p>
              {describeError(readiness.error).requestId && (
                <p className="mt-1 text-muted-foreground">
                  Request ID: <code>{describeError(readiness.error).requestId}</code>
                </p>
              )}
            </div>
          )}

          {data && (
            <>
              <p className="mb-2 text-sm" data-testid="overall-status">
                {data.status === "ok" ? (
                  <span className="font-medium text-success">All systems operational</span>
                ) : (
                  <span className="font-medium text-destructive">Some services need attention</span>
                )}
              </p>
              <ul className="divide-y">
                {(Object.keys(data.checks) as (keyof ReadinessResponse["checks"])[]).map((name) => (
                  <CheckRow key={name} name={name} check={data.checks[name]} />
                ))}
              </ul>
            </>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
