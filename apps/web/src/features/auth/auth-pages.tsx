import type { MessageOut, SessionOut } from "@knowflow/shared";
import { PASSWORD_MIN_LENGTH } from "@knowflow/shared";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { Field } from "@/components/form/field";
import { FormError } from "@/components/form/form-error";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError, apiPost } from "@/lib/api";
import { getLastWorkspace } from "@/lib/last-workspace";
import { Link, navigate, useLocation } from "@/lib/router";

import { AuthLayout } from "./auth-layout";
import { sessionKey } from "./use-session";
import { emailProblem, passwordProblem } from "./validation";

/** Where to go after signing in: the requested page, else the last workspace, else the first one. */
export function homeFor(session: SessionOut, next: string | null): string {
  if (next?.startsWith("/") && !next.startsWith("//")) return next;
  const last = getLastWorkspace();
  const match = session.workspaces.find((w) => w.id === last) ?? session.workspaces[0];
  return match ? `/w/${match.id}` : "/workspaces/new";
}

// ---------------------------------------------------------------- login
export function LoginPage() {
  const { search } = useLocation();
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => apiPost<SessionOut>("/auth/login", { email, password }),
    onSuccess: (session) => {
      client.setQueryData(sessionKey, session);
      navigate(homeFor(session, search.get("next")), { replace: true });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate();
  }

  const notice = search.get("notice");
  return (
    <AuthLayout
      title="Sign in"
      description="Welcome back to KnowFlow AI."
      footer={
        <>
          New here? <Link to="/register" className="font-medium text-primary underline">Create an account</Link>
        </>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {notice === "registered" && (
          <Alert variant="success">Account created. Check your email to verify it, then sign in.</Alert>
        )}
        {notice === "password-reset" && <Alert variant="success">Password changed. Sign in with your new password.</Alert>}
        {notice === "signed-out" && <Alert>You have been signed out.</Alert>}
        <FormError error={login.error} />
        <Field label="Email" type="email" autoComplete="email" required value={email}
               onChange={(e) => setEmail(e.target.value)} />
        <Field label="Password" type="password" autoComplete="current-password" required value={password}
               onChange={(e) => setPassword(e.target.value)} />
        <div className="flex items-center justify-between">
          <Link to="/forgot-password" className="text-sm text-primary underline">Forgot your password?</Link>
          <Button type="submit" disabled={login.isPending || !email || !password}>
            {login.isPending ? "Signing in…" : "Sign in"}
          </Button>
        </div>
      </form>
    </AuthLayout>
  );
}

// ---------------------------------------------------------------- register
export function RegisterPage() {
  const [form, setForm] = useState({ display_name: "", email: "", password: "" });
  const [touched, setTouched] = useState(false);
  const register = useMutation({
    mutationFn: () => apiPost<MessageOut>("/auth/register", form),
    onSuccess: () => navigate("/login?notice=registered", { replace: true }),
  });
  const problems = {
    display_name: form.display_name.trim() ? undefined : "Enter your name.",
    email: emailProblem(form.email),
    password: passwordProblem(form.password),
  };
  const serverError = register.error instanceof ApiError ? register.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (Object.values(problems).some(Boolean)) return;
    register.mutate();
  }

  const show = (field: keyof typeof problems) => (touched ? problems[field] : undefined) ?? serverError?.fieldError(field);
  return (
    <AuthLayout
      title="Create your account"
      description="Start organizing your team's knowledge."
      footer={
        <>
          Already have an account? <Link to="/login" className="font-medium text-primary underline">Sign in</Link>
        </>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {register.error && !serverError?.details.length && <FormError error={register.error} />}
        <Field label="Name" autoComplete="name" value={form.display_name} error={show("display_name")}
               onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
        <Field label="Email" type="email" autoComplete="email" value={form.email} error={show("email")}
               onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <Field label="Password" type="password" autoComplete="new-password" value={form.password}
               error={show("password")} hint={`At least ${PASSWORD_MIN_LENGTH} characters.`}
               onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <Button type="submit" disabled={register.isPending}>
          {register.isPending ? "Creating account…" : "Create account"}
        </Button>
      </form>
    </AuthLayout>
  );
}

// ---------------------------------------------------------------- verify email
export function VerifyEmailPage() {
  const { search } = useLocation();
  const token = search.get("token") ?? "";
  const client = useQueryClient();
  const verify = useMutation({
    mutationFn: () => apiPost<MessageOut>("/auth/verify-email", { token }),
    onSuccess: () => client.invalidateQueries({ queryKey: sessionKey }),
  });
  const started = useRef(false);
  useEffect(() => {
    // Run once even under React StrictMode's double effects (the token is single-use).
    if (token && !started.current) {
      started.current = true;
      verify.mutate();
    }
  }, [token, verify]);

  return (
    <AuthLayout title="Verify your email">
      <div aria-live="polite" className="flex flex-col gap-4">
        {!token && <Alert variant="error">This verification link is incomplete.</Alert>}
        {verify.isPending && <p className="text-sm text-muted-foreground">Verifying…</p>}
        {verify.isSuccess && <Alert variant="success">Your email address is verified.</Alert>}
        <FormError error={verify.error} />
        {(verify.isSuccess || verify.isError || !token) && (
          <Button asChild variant="outline">
            <Link to="/">Continue</Link>
          </Button>
        )}
      </div>
    </AuthLayout>
  );
}

// ---------------------------------------------------------------- forgot / reset password
export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const request = useMutation({ mutationFn: () => apiPost<MessageOut>("/auth/password-reset/request", { email }) });
  return (
    <AuthLayout
      title="Reset your password"
      description="We will email you a link to choose a new password."
      footer={<Link to="/login" className="text-primary underline">Back to sign in</Link>}
    >
      {request.isSuccess ? (
        <Alert variant="success">{request.data.message}</Alert>
      ) : (
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            request.mutate();
          }}
        >
          <FormError error={request.error} />
          <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          <Button type="submit" disabled={request.isPending || Boolean(emailProblem(email))}>
            {request.isPending ? "Sending…" : "Send reset link"}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const { search } = useLocation();
  const token = search.get("token") ?? "";
  const client = useQueryClient();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [touched, setTouched] = useState(false);
  const reset = useMutation({
    mutationFn: () => apiPost<MessageOut>("/auth/password-reset/confirm", { token, new_password: password }),
    onSuccess: () => {
      client.setQueryData(sessionKey, null); // every session was signed out
      navigate("/login?notice=password-reset", { replace: true });
    },
  });
  const passwordError = touched ? passwordProblem(password) : undefined;
  const confirmError = touched && confirm !== password ? "The passwords do not match." : undefined;

  return (
    <AuthLayout title="Choose a new password" description="You will be signed out on all devices.">
      {!token ? (
        <Alert variant="error">This reset link is incomplete. Request a new one.</Alert>
      ) : (
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (!passwordProblem(password) && confirm === password) reset.mutate();
          }}
        >
          <FormError error={reset.error} />
          {reset.error instanceof ApiError && reset.error.code === "INVALID_TOKEN" && (
            <Link to="/forgot-password" className="text-sm text-primary underline">Request a new link</Link>
          )}
          <Field label="New password" type="password" autoComplete="new-password" value={password}
                 error={passwordError} hint={`At least ${PASSWORD_MIN_LENGTH} characters.`}
                 onChange={(e) => setPassword(e.target.value)} />
          <Field label="Confirm new password" type="password" autoComplete="new-password" value={confirm}
                 error={confirmError} onChange={(e) => setConfirm(e.target.value)} />
          <Button type="submit" disabled={reset.isPending}>
            {reset.isPending ? "Saving…" : "Change password"}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
