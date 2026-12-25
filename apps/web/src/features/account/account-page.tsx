import type { SessionOut, UserOut } from "@knowflow/shared";
import { PASSWORD_MIN_LENGTH } from "@knowflow/shared";
import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { PageHeader } from "@/components/page";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useRefreshSession } from "@/features/auth/use-session";
import { passwordProblem } from "@/features/auth/validation";
import { ApiError, apiPatch, apiPost } from "@/lib/api";

function ProfileSection({ user }: { user: UserOut }) {
  const refresh = useRefreshSession();
  const [name, setName] = useState(user.display_name);
  const save = useMutation({
    mutationFn: () => apiPatch<UserOut>("/auth/profile", { display_name: name }),
    onSuccess: () => refresh(),
  });
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Profile</CardTitle>
        <CardDescription>Your name is shown to other members of your workspaces.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="flex flex-col gap-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Name" autoComplete="name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <Field label="Email" value={user.email} readOnly hint={user.email_verified ? "Verified." : "Not verified yet."} />
          <FormError error={save.error} />
          {save.isSuccess && name.trim() === user.display_name && <Alert variant="success">Profile saved.</Alert>}
          <Button type="submit" className="self-start" disabled={!name.trim() || name.trim() === user.display_name || save.isPending}>
            Save profile
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function PasswordSection() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [touched, setTouched] = useState(false);
  const change = useMutation({
    mutationFn: () => apiPost<void>("/auth/password", { current_password: current, new_password: next }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setConfirm("");
      setTouched(false);
    },
  });
  const wrong = change.error instanceof ApiError && change.error.code === "WRONG_PASSWORD";
  const fieldError = change.error instanceof ApiError ? change.error.fieldError("new_password") : undefined;
  return (
    <Card layout="split">
      <CardHeader>
        <CardTitle>Password</CardTitle>
        <CardDescription>Changing it signs you out on all other devices.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            setTouched(true);
            if (current && !passwordProblem(next) && next === confirm) change.mutate();
          }}
        >
          <Field label="Current password" type="password" autoComplete="current-password" value={current}
                 error={wrong ? change.error?.message : touched && !current ? "Enter your current password." : undefined}
                 onChange={(e) => setCurrent(e.target.value)} />
          <Field label="New password" type="password" autoComplete="new-password" value={next}
                 error={(touched ? passwordProblem(next) : undefined) ?? fieldError} hint={`At least ${PASSWORD_MIN_LENGTH} characters.`}
                 onChange={(e) => setNext(e.target.value)} />
          <Field label="Confirm new password" type="password" autoComplete="new-password" value={confirm}
                 error={touched && next !== confirm ? "The passwords do not match." : undefined}
                 onChange={(e) => setConfirm(e.target.value)} />
          {!wrong && !fieldError && <FormError error={change.error} />}
          {change.isSuccess && <Alert variant="success">Password changed. Other devices were signed out.</Alert>}
          <Button type="submit" className="self-start" disabled={change.isPending}>
            Change password
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function AccountPage({ session }: { session: SessionOut }) {
  return (
    <div className="flex max-w-4xl flex-col gap-8">
      <PageHeader title="Account settings" />
      <ProfileSection user={session.user} />
      <PasswordSection />
    </div>
  );
}
