import type { WorkspaceMembershipOut } from "@knowflow/shared";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { FormError } from "@/components/form/form-error";
import { PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useRefreshSession } from "@/features/auth/use-session";
import { myInvitationsKey, useMyInvitations } from "@/features/workspaces/app-shell";
import { apiPost } from "@/lib/api";
import { navigate } from "@/lib/router";

export function InvitationsPage() {
  const invitations = useMyInvitations();
  const client = useQueryClient();
  const refresh = useRefreshSession();
  const accept = useMutation({
    mutationFn: (id: string) => apiPost<WorkspaceMembershipOut>(`/invitations/${id}/accept`),
    onSuccess: async (workspace) => {
      await Promise.all([refresh(), client.invalidateQueries({ queryKey: myInvitationsKey })]);
      navigate(`/w/${workspace.id}`);
    },
  });
  const reject = useMutation({
    mutationFn: (id: string) => apiPost<void>(`/invitations/${id}/reject`),
    onSuccess: () => client.invalidateQueries({ queryKey: myInvitationsKey }),
  });

  return (
    <div className="flex max-w-3xl flex-col gap-5">
      <PageHeader title="Invitations" description="Workspaces you have been invited to join." />
        {invitations.isPending && <p role="status" className="text-sm text-muted-foreground">Loading…</p>}
        <FormError error={invitations.error ?? accept.error ?? reject.error} />
        {invitations.data && !invitations.data.email_verified && (
          <Alert variant="warning">Verify your email address to see and accept invitations.</Alert>
        )}
        {invitations.data?.email_verified && invitations.data.invitations.length === 0 && (
          <p className="text-sm text-muted-foreground">You have no pending invitations.</p>
        )}
        {invitations.data && invitations.data.invitations.length > 0 && (
          <ul className="divide-y border-y">
            {invitations.data.invitations.map((i) => (
              <li key={i.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between"
                  data-testid={`invitation-${i.workspace.name}`}>
                <div className="text-sm">
                  <p className="text-base font-semibold">{i.workspace.name}</p>
                  <p className="text-muted-foreground">
                    {i.invited_by ? `${i.invited_by} invited you` : "You were invited"} as {i.role} · expires{" "}
                    {new Date(i.expires_at).toLocaleDateString()}
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button onClick={() => accept.mutate(i.id)} disabled={accept.isPending}>
                    Accept
                  </Button>
                  <Button variant="outline" onClick={() => reject.mutate(i.id)} disabled={reject.isPending}>
                    Decline
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}
