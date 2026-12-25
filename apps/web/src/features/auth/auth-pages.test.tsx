import type { SessionOut } from "@knowflow/shared";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setLastWorkspace } from "@/lib/last-workspace";
import { bodyOf, json, renderWithQuery, stubApi } from "@/test/render";

import { homeFor, LoginPage, RegisterPage, ResetPasswordPage, VerifyEmailPage } from "./auth-pages";
import { emailProblem, passwordProblem } from "./validation";

const session: SessionOut = {
  user: { id: "u1", email: "ada@example.com", display_name: "Ada", email_verified: true },
  workspaces: [
    { id: "w1", name: "One", slug: "one", role: "owner" },
    { id: "w2", name: "Two", slug: "two", role: "member" },
  ],
  csrf_token: "t.t",
} as SessionOut;

beforeEach(() => window.history.replaceState(null, "", "/"));
afterEach(() => {
  vi.unstubAllGlobals();
  setLastWorkspace(null);
});

describe("validation", () => {
  it("checks password length and email shape", () => {
    expect(passwordProblem("short")).toMatch(/at least/);
    expect(passwordProblem("a".repeat(12))).toBeUndefined();
    expect(passwordProblem("a".repeat(129))).toMatch(/at most/);
    expect(emailProblem("nope")).toBeDefined();
    expect(emailProblem("ada@example.com")).toBeUndefined();
  });
});

describe("homeFor", () => {
  it("prefers a safe next path, then the last workspace, then the first", () => {
    expect(homeFor(session, "/invitations")).toBe("/invitations");
    expect(homeFor(session, "//evil.example")).toBe("/w/w1");
    expect(homeFor(session, "https://evil.example")).toBe("/w/w1");
    setLastWorkspace("w2");
    expect(homeFor(session, null)).toBe("/w/w2");
    setLastWorkspace("gone");
    expect(homeFor(session, null)).toBe("/w/w1");
    expect(homeFor({ ...session, workspaces: [] }, null)).toBe("/workspaces/new");
  });
});

describe("LoginPage", () => {
  it("signs in and goes to the workspace", async () => {
    const fetchMock = stubApi({ "POST /api/auth/login": () => json(200, session) });
    renderWithQuery(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ada@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(window.location.pathname).toBe("/w/w1"));
    expect(bodyOf(fetchMock, "POST /api/auth/login")).toEqual({
      email: "ada@example.com",
      password: "correct horse battery",
    });
  });

  it("shows the generic error for bad credentials", async () => {
    stubApi({
      "POST /api/auth/login": () =>
        json(401, { error: { code: "INVALID_CREDENTIALS", message: "Invalid email or password.", request_id: "r-12345678" } }),
    });
    renderWithQuery(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ada@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong password!!" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Invalid email or password.")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
  });
});

describe("RegisterPage", () => {
  it("validates before calling the API", async () => {
    const fetchMock = stubApi({});
    renderWithQuery(<RegisterPage />);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText(/Use at least 12 characters/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("registers and sends the user to sign in", async () => {
    const fetchMock = stubApi({ "POST /api/auth/register": () => json(202, { message: "Check your email." }) });
    renderWithQuery(<RegisterPage />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ada" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ada@example.com" } });
    fireEvent.change(screen.getByLabelText(/^Password/), { target: { value: "a long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(window.location.search).toBe("?notice=registered"));
    expect(bodyOf(fetchMock, "POST /api/auth/register")).toEqual({
      display_name: "Ada",
      email: "ada@example.com",
      password: "a long password",
    });
  });
});

describe("token pages", () => {
  it("verifies the email token exactly once", async () => {
    window.history.replaceState(null, "", "/verify-email?token=tok123");
    const fetchMock = stubApi({ "POST /api/auth/verify-email": () => json(200, { message: "Verified" }) });
    renderWithQuery(<VerifyEmailPage />);
    expect(await screen.findByText("Your email address is verified.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(bodyOf(fetchMock, "POST /api/auth/verify-email")).toEqual({ token: "tok123" });
  });

  it("reset requires matching passwords and then signs in again", async () => {
    window.history.replaceState(null, "", "/reset-password?token=tok456");
    const fetchMock = stubApi({ "POST /api/auth/password-reset/confirm": () => json(200, { message: "Done" }) });
    renderWithQuery(<ResetPasswordPage />);
    fireEvent.change(screen.getByLabelText(/^New password/), { target: { value: "a new long password" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "different password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("The passwords do not match.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "a new long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(window.location.search).toBe("?notice=password-reset"));
    expect(bodyOf(fetchMock, "POST /api/auth/password-reset/confirm")).toEqual({
      token: "tok456",
      new_password: "a new long password",
    });
  });
});
