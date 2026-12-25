import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { stackEnv } from "./global-setup";
import { addMember, apiPost, newClient, signUpVerified } from "./support";

/** Takes the README screenshots from the running app with the fictional demo workspace. */
test("screenshots", async ({ browser }, testInfo) => {
  const directory = process.env.SCREENSHOT_DIR as string;
  mkdirSync(testInfo.outputDir, { recursive: true });
  const mobile = testInfo.project.name === "mobile";
  const { context, page } = await newClient(browser, testInfo);
  const shot = (name: string, target: Page = page) =>
    target.screenshot({ path: join(directory, `${name}${mobile ? "-mobile" : ""}.png`), animations: "disabled" });

  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await shot("landing");
  await page.goto("/login");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await shot("sign-in");

  await signUpVerified(context, "Ada");
  const { id } = (await (await apiPost(context.request, "/api/demo/workspace")).json()) as { id: string };
  const base = `/w/${id}`;
  await page.goto(base);
  await expect(page.getByText("5 documents you can read.")).toBeVisible();
  await expect(page.getByTestId("processing-progress")).toHaveCount(0);
  await shot("home");
  await page.goto(`${base}/documents`);
  await expect(page.getByRole("list", { name: "Documents" }).getByText("Ready")).toHaveCount(5);
  await shot("documents");
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByTestId("file-input").setInputFiles([
    { name: "visitor-policy.md", mimeType: "text/markdown", buffer: Buffer.from("# Visitors\n\nVisitors wear a badge at all times.") },
    { name: "scan.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7 damaged") },
  ]);
  await expect(page.getByRole("list", { name: "Upload progress" }).getByText(/Ready|Failed/)).toHaveCount(2);
  await shot("upload");

  await page.goto(`${base}/chat`);
  await expect(page.getByRole("list", { name: "Sample questions" })).toBeVisible();
  await shot("assistant-start");
  await page.getByRole("button", { name: /maximum payload/ }).click();
  await expect(page.getByTestId("source-1")).toBeVisible();
  await page.getByRole("button", { name: "Good answer" }).click();
  await page.getByRole("button", { name: "Close" }).click();
  await shot("assistant");
  await page.getByTestId("source-1").getByRole("link").click();
  await expect(page.getByTestId("cited-passage")).toBeFocused();
  await shot("cited-passage");
  for (const question of ["How quickly must a lost laptop be reported?", "What is the company's stock price?"]) {
    const { id: conversation } = (await (await apiPost(context.request, `/api/workspaces/${id}/conversations`, {})).json()) as { id: string };
    expect((await apiPost(context.request, `/api/workspaces/${id}/conversations/${conversation}/messages`, { question })).status()).toBe(201);
  }

  const member = await newClient(browser, testInfo);
  const email = await signUpVerified(member.context, "Grace");
  await addMember(context, member.context, email, id);
  await page.goto(`${base}/collections`);
  await expect(page.getByRole("list", { name: "Collections" })).toBeVisible();
  await shot("collections");
  await page.getByRole("link", { name: "People and policies" }).click();
  await page.getByLabel("Member").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Give access" }).click();
  await expect(page.getByTestId(`access-${email}`)).toBeVisible();
  await shot("collection-access");
  execFileSync("uv", ["run", "--project", "../..", "python", "-m", "knowflow_api.evaluation", "--out", join(testInfo.outputDir, "report")], {
    cwd: "../api",
    env: { ...process.env, ...stackEnv("http://localhost:4173") },
  });
  await page.goto(`${base}/admin`);
  await expect(page.getByText("Recall@6")).toBeVisible();
  await expect(page.getByRole("list", { name: "Rated answers" }).getByRole("listitem")).toHaveCount(1);
  await page.screenshot({ path: join(directory, `dashboard${mobile ? "-mobile" : ""}.png`), fullPage: true });
  await page.goto(`${base}/settings`);
  await expect(page.getByRole("list", { name: "Workspace members" })).toBeVisible();
  await shot("settings");
  await page.goto("/account");
  await expect(page.getByLabel("Current password")).toBeVisible();
  await shot("account");
  await context.close();
  await member.context.close();
});
