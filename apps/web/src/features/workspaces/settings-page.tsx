import type { InvitableRole, InvitationOut, MemberOut, SessionOut, WorkspaceOut, WorkspaceRole } from "@knowflow/shared";
import { hasRole } from "@knowflow/shared";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useRefreshSession } from "@/features/auth/use-session";
import { ApiError, apiDelete, apiGet, apiPatch, apiPost } from "@/lib/api";
import { setLastWorkspace } from "@/lib/last-workspace";
import { navigate } from "@/lib/router";

import { membersKey, RoleBadge, useWorkspace, WorkspaceNotFound, workspaceKey } from "./workspace-pages";

const invitationsKey = (id: string) => ["workspace", id, "invitations"] as const;

/** UI mirror of the server's rules (the API is the authority). */
export function canChangeRole(actor: WorkspaceRole, target: WorkspaceRole): boolean {
  return hasRole(actor, "admin") && (target !== "owner" || actor === "owner");
}

export function assignableRoles(actor: WorkspaceRole): WorkspaceRole[] {
  return actor === "owner" ? ["owner", "admin", "member"] : ["admin", "member"];
}

function GeneralSection({ workspace }: { workspace: WorkspaceOut }) {
  const client = useQueryClient();
  const refresh = useRefreshSession();
  const [name, setName] = useState(workspace.name);
  const rename = useMutation({
    mutationFn: () => apiPatch<WorkspaceOut>(`/workspaces/${workspace.id}`, { name }),
    onSuccess: async (updated) => {
      client.setQueryData(workspaceKey(workspace.id), updated);
      await refresh();
    },
  });
  const canEdit = hasRole(workspace.role, "admin");

  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>General</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            rename.mutate();
          }}
        >
          <div className="flex-1">
            <Field label="Workspace name" value={name} disabled={!canEdit} maxLength={120}
                   onChange={(e) => setName(e.target.value)} />
          </div>
          {canEdit && (
            <Button type="submit" disabled={rename.isPending || name.trim().length < 2 || name === workspace.name}>
              Save
            </Button>
          )}
        </form>
        <div className="mt-3">
          <FormError error={rename.error} />
          {rename.isSuccess && <Alert variant="success">Workspace renamed.</Alert>}
        </div>
      </CardContent>
    </Card>
  );
}

function MemberRow({ member, workspace, session }: { member: MemberOut; workspace: WorkspaceOut; session: SessionOut }) {
  const client = useQueryClient();
  const refresh = useRefreshSession();
  const isSelf = member.user_id === session.user.id;
  const invalidate = () => client.invalidateQueries({ queryKey: membersKey(workspace.id) });
  const changeRole = useMutation({
    mutationFn: (role: WorkspaceRole) => apiPatch<void>(`/workspaces/${workspace.id}/members/${member.user_id}`, { role }),
    onSuccess: async () => {
      await invalidate();
      if (isSelf) {
        await client.invalidateQueries({ queryKey: workspaceKey(workspace.id) });
        await refresh();
      }
    },
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(`/workspaces/${workspace.id}/members/${member.user_id}`),
    onSuccess: invalidate,
  });
  const editable = !isSelf && canChangeRole(workspace.role, member.role);

  return (
    <li className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between" data-testid={`member-${member.email}`}>
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold">
          {member.display_name} {isSelf && <span className="text-muted-foreground">(you)</span>}
        </p>
        <p className="truncate text-sm text-muted-foreground">{member.email}</p>
      </div>
      <div className="flex items-center gap-2">
        {editable ? (
          <Select
            aria-label={`Role for ${member.display_name}`}
            value={member.role}
            disabled={changeRole.isPending}
            onChange={(e) => changeRole.mutate(e.target.value as WorkspaceRole)}
          >
            {assignableRoles(workspace.role).map((r) => (
              <option key={r} value={r}>
                {r[0]?.toUpperCase()}
                {r.slice(1)}
              </option>
            ))}
          </Select>
        ) : (
          <RoleBadge role={member.role} />
        )}
        {editable && (
          <Button variant="outline" size="sm" onClick={() => remove.mutate()} disabled={remove.isPending}
                  aria-label={`Remove ${member.display_name}`}>
            Remove
          </Button>
        )}
      </div>
      {(changeRole.error || remove.error) && (
        <div className="w-full sm:w-auto">
          <FormError error={changeRole.error ?? remove.error} />
        </div>
      )}
    </li>
  );
}

function MembersSection({ workspace, session }: { workspace: WorkspaceOut; session: SessionOut }) {
  const members = useQuery({
    queryKey: membersKey(workspace.id),
    queryFn: ({ signal }) => apiGet<MemberOut[]>(`/workspaces/${workspace.id}/members`, { signal }),
  });
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Members</CardTitle>
        <CardDescription>Owners manage everything; admins manage members and invitations; members have access.</CardDescription>
      </CardHeader>
      <CardContent>
        {members.isPending && <p role="status" className="text-sm text-muted-foreground">Loading members…</p>}
        <FormError error={members.error} />
        {members.data && (
          <ul className="-mt-3 divide-y" aria-label="Workspace members">
            {members.data.map((m) => (
              <MemberRow key={m.user_id} member={m} workspace={workspace} session={session} />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function InvitationsSection({ workspace }: { workspace: WorkspaceOut }) {
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<InvitableRole>("member");
  const pending = useQuery({
    queryKey: invitationsKey(workspace.id),
    queryFn: ({ signal }) => apiGet<InvitationOut[]>(`/workspaces/${workspace.id}/invitations`, { signal }),
  });
  const invalidate = () => client.invalidateQueries({ queryKey: invitationsKey(workspace.id) });
  const invite = useMutation({
    mutationFn: () => apiPost<InvitationOut>(`/workspaces/${workspace.id}/invitations`, { email, role }),
    onSuccess: async () => {
      setEmail("");
      await invalidate();
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => apiDelete(`/workspaces/${workspace.id}/invitations/${id}`),
    onSuccess: invalidate,
  });
  const emailError = invite.error instanceof ApiError ? invite.error.fieldError("email") : undefined;

  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Invitations</CardTitle>
        <CardDescription>People join by signing in with the invited, verified email address.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            invite.mutate();
          }}
        >
          <div className="flex-1">
            <Field label="Email address" type="email" value={email} error={emailError}
                   onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="invite-role">Role</Label>
            <Select id="invite-role" value={role} onChange={(e) => setRole(e.target.value as InvitableRole)}>
              <option value="member">Member</option>
              <option value="admin">Admin</option>
            </Select>
          </div>
          <Button type="submit" disabled={invite.isPending || !email}>
            {invite.isPending ? "Sending…" : "Send invitation"}
          </Button>
        </form>
        {!emailError && <FormError error={invite.error} />}
        {invite.isSuccess && <Alert variant="success">Invitation sent to {invite.data.email}.</Alert>}

        {pending.data && pending.data.length > 0 && (
          <ul className="divide-y rounded-md border" aria-label="Pending invitations">
            {pending.data.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <div className="min-w-0 text-sm">
                  <span className="font-medium">{i.email}</span>{" "}
                  <span className="text-muted-foreground">
                    as {i.role} · expires {new Date(i.expires_at).toLocaleDateString()}
                  </span>
                </div>
                <Button variant="ghost" size="sm" onClick={() => revoke.mutate(i.id)} aria-label={`Revoke invitation for ${i.email}`}>
                  Revoke
                </Button>
              </li>
            ))}
          </ul>
        )}
        <FormError error={revoke.error ?? pending.error} />
      </CardContent>
    </Card>
  );
}

function LeaveSection({ workspace, session }: { workspace: WorkspaceOut; session: SessionOut }) {
  const client = useQueryClient();
  const refresh = useRefreshSession();
  const [confirming, setConfirming] = useState(false);
  const leave = useMutation({
    mutationFn: () => apiDelete(`/workspaces/${workspace.id}/members/${session.user.id}`),
    onSuccess: async () => {
      setLastWorkspace(null);
      client.removeQueries({ queryKey: ["workspace", workspace.id] });
      await refresh();
      navigate("/", { replace: true });
    },
  });
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm">Leave this workspace. You will lose access until someone invites you again.</p>
      <div className="flex gap-2">
        {confirming ? (
          <>
            <Button variant="outline" onClick={() => leave.mutate()} disabled={leave.isPending}>
              Yes, leave {workspace.name}
            </Button>
            <Button variant="ghost" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <Button variant="outline" onClick={() => setConfirming(true)}>
            Leave workspace
          </Button>
        )}
      </div>
      <FormError error={leave.error} />
    </div>
  );
}

function DeleteSection({ workspace }: { workspace: WorkspaceOut }) {
  const client = useQueryClient();
  const refresh = useRefreshSession();
  const [typed, setTyped] = useState("");
  const remove = useMutation({
    mutationFn: () => apiDelete(`/workspaces/${workspace.id}`),
    onSuccess: async () => {
      setLastWorkspace(null);
      client.removeQueries({ queryKey: ["workspace", workspace.id] });
      await refresh();
      navigate("/", { replace: true });
    },
  });
  return (
    <div className="flex flex-col gap-2 border-t pt-4">
      <p className="text-sm">
        Delete this workspace and everything in it for all members. This cannot be undone. Type the workspace name to
        confirm.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input aria-label="Type the workspace name to confirm deletion" value={typed} onChange={(e) => setTyped(e.target.value)} />
        <Button
          variant="destructive"
          disabled={typed !== workspace.name || remove.isPending}
          onClick={() => remove.mutate()}
        >
          Delete workspace
        </Button>
      </div>
      <FormError error={remove.error} />
    </div>
  );
}

export function WorkspaceSettingsPage({ workspaceId, session }: { workspaceId: string; session: SessionOut }) {
  const workspace = useWorkspace(workspaceId);
  if (workspace.isPending) return <p role="status" className="text-sm text-muted-foreground">Loading…</p>;
  if (workspace.error instanceof ApiError && workspace.error.status === 404) return <WorkspaceNotFound />;
  if (workspace.isError) return <FormError error={workspace.error} />;
  const w = workspace.data;

  return (
    <div className="flex flex-col gap-8">
      <PageHeader title={`${w.name} settings`} actions={<RoleBadge role={w.role} />} />
      <GeneralSection workspace={w} />
      <MembersSection workspace={w} session={session} />
      {hasRole(w.role, "admin") && <InvitationsSection workspace={w} />}
      <Card layout="split">
        <CardHeader>
          <CardTitle>Membership</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <LeaveSection workspace={w} session={session} />
          {w.role === "owner" && <DeleteSection workspace={w} />}
        </CardContent>
      </Card>
    </div>
  );
}
