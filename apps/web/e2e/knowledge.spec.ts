import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

import {
  addDocument,
  addMember,
  createCollection,
  createWorkspace,
  expectAccessible,
  newClient,
  PASSWORD,
  signUpVerified,
} from "./support";

const sample = (name: string) => ({
  name,
  mimeType: "application/octet-stream",
  buffer: readFileSync(new URL(`../../api/src/knowflow_api/evaluation/samples/${name}`, import.meta.url)),
});

const HANDBOOK = "# Leave\n\nEmployees receive 27 days of annual leave.\n\n# Travel\n\nTrains are preferred for short trips.";

async function askInChat(page: Page, question: string) {
  await page.getByLabel("Your question").fill(question);
  await page.getByRole("button", { name: "Send question" }).click();
}

test.describe("knowledge assistant", () => {
  test("collection, upload, answer, citation and feedback", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Owner");
    const ws = await createWorkspace(context, "Robotics");

    // Without a collection the library explains what to do first.
    await page.goto(`/w/${ws}/documents`);
    await page.getByRole("link", { name: "Create a collection" }).click();
    await page.getByLabel("Name").fill("Product guides");
    await page.getByRole("button", { name: "Create collection" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Product guides" })).toBeVisible();
    await page.getByRole("link", { name: "Open 0 documents" }).click();

    // Every supported type goes through the real worker; a fake PDF is refused with a reason.
    await page.getByRole("button", { name: "Upload" }).click();
    await page.getByTestId("file-input").setInputFiles([
      sample("pickpal-user-guide.pdf"),
      sample("information-security-policy.docx"),
      sample("support-faq.txt"),
      sample("employee-handbook.md"),
      { name: "fake.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf") },
      { name: "program.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") },
    ]);
    const progress = page.getByRole("list", { name: "Upload progress" });
    await expect(progress.getByText("Ready")).toHaveCount(4);
    await expect(progress.getByText("Failed")).toHaveCount(2);
    await expect(page.getByTestId("upload-program.exe")).toContainText("Only PDF, DOCX, TXT and Markdown");
    await expect(page.getByRole("list", { name: "Documents" }).getByRole("listitem")).toHaveCount(4);
    await expectAccessible(page);

    await page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name: "Assistant" }).click();
    await askInChat(page, "How long does a full battery charge take?");
    const answer = page.getByRole("article", { name: "Answer" });
    await expect(answer).toContainText("90 minutes");
    await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("How long does a full battery charge take?");

    // The marker leads to the source, and the source to the exact passage in the document.
    await answer.getByRole("button", { name: /Source 1: pickpal-user-guide, page 2/ }).click();
    await expect(answer.getByTestId("source-1")).toBeFocused();
    await answer.getByRole("button", { name: "Bad answer" }).click();
    await answer.getByLabel(/What was good or wrong/).fill("Please add the fast charger.");
    await answer.getByRole("button", { name: "Save comment" }).click();
    await expect(answer.getByText("Your comment: Please add the fast charger.")).toBeVisible();
    await expectAccessible(page);
    await answer.getByTestId("source-1").getByRole("link", { name: "pickpal-user-guide" }).click();
    await expect(page.getByTestId("cited-passage")).toContainText("90 minutes");
    await expect(page.getByTestId("cited-passage")).toContainText("Page 2");
    await expectAccessible(page);

    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Download" }).click();
    expect((await download).suggestedFilename()).toBe("pickpal-user-guide.pdf");

    // The dashboard shows what just happened.
    await page.goto(`/w/${ws}/admin`);
    await expect(page.getByText("of 4 uploaded")).toBeVisible();
    await expect(page.getByRole("list", { name: "Rated answers" })).toContainText("Please add the fast charger.");
    await expectAccessible(page);
    await context.close();
  });

  test("honest refusal, follow-up questions and conversation history", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Curious");
    const ws = await createWorkspace(context, "History");
    await addDocument(context, ws, await createCollection(context, ws, "HR"), "handbook.md", HANDBOOK);

    await page.goto(`/w/${ws}/chat`);
    await expect(page.getByText("Demo mode.")).toBeVisible(); // the mock provider is never passed off as AI
    await askInChat(page, "What is the capital of France?");
    await expect(page.getByText(/does not contain enough information/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Sources" })).toHaveCount(0);
    await askInChat(page, "How many days of annual leave do employees receive?");
    await expect(page.getByRole("article", { name: "Answer" }).last()).toContainText("27 days");

    await page.getByRole("button", { name: "Rename" }).click();
    await page.getByLabel("Conversation title").fill("Leave questions");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Leave questions" })).toBeVisible();

    await page.reload();
    await expect(page.getByRole("article", { name: "Answer" })).toHaveCount(2);
    if (testInfo.project.name === "mobile") await page.getByText("Conversation history").click();
    await expect(page.getByRole("navigation", { name: "Conversations" }).getByRole("link", { name: /Leave questions/ })).toBeVisible();

    await page.getByRole("button", { name: "Delete", exact: true }).click();
    await page.getByRole("group", { name: "Delete this conversation?" }).getByRole("button", { name: "Delete" }).click();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByRole("link", { name: /Leave questions/ })).toHaveCount(0);
    await context.close();
  });

  test("a failed answer is explained and can be sent again", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Patient");
    const ws = await createWorkspace(context, "Outage");
    await addDocument(context, ws, await createCollection(context, ws, "HR"), "handbook.md", HANDBOOK);
    let fail = true;
    await page.route("**/messages", async (route) => {
      if (!fail) return route.continue();
      fail = false;
      return route.fulfill({
        status: 504,
        json: { error: { code: "AI_TIMEOUT", message: "The AI service took too long to answer. Please try again.", request_id: "r-1" } },
      });
    });
    await page.goto(`/w/${ws}/chat`);
    await askInChat(page, "How many days of annual leave do employees receive?");
    await expect(page.getByText("The AI service took too long to answer.")).toBeVisible();
    await page.getByRole("button", { name: "Send again" }).click();
    await expect(page.getByRole("article", { name: "Answer" })).toContainText("27 days");
    await expect(page.getByText("The AI service took too long to answer.")).toHaveCount(0);
    await context.close();
  });

  test("collection permissions decide what a member can see and ask", async ({ browser }, testInfo) => {
    const owner = await newClient(browser, testInfo);
    const member = await newClient(browser, testInfo);
    await signUpVerified(owner.context, "Olivia");
    const memberEmail = await signUpVerified(member.context, "Max");
    const ws = await createWorkspace(owner.context, "Permissions");
    await addMember(owner.context, member.context, memberEmail, ws);
    const collection = await createCollection(owner.context, ws, "Board only");
    const document = await addDocument(owner.context, ws, collection, "merger.md", "The merger codename is Bluebird.");

    const { page } = member;
    await page.goto(`/w/${ws}/documents`);
    await expect(page.getByText("Nothing shared with you yet")).toBeVisible();
    await page.goto(`/w/${ws}/documents/${document}`);
    await expect(page.getByRole("heading", { name: "Document not available" })).toBeVisible();
    await page.goto(`/w/${ws}/chat`);
    await askInChat(page, "What is the merger codename?");
    await expect(page.getByText(/does not contain enough information/)).toBeVisible();
    await expect(page.getByRole("link", { name: "Dashboard" })).toHaveCount(0);

    // The owner gives access; it works at once.
    await owner.page.goto(`/w/${ws}/collections/${collection}`);
    await owner.page.getByLabel("Member").selectOption({ label: `Max (${memberEmail})` });
    await owner.page.getByRole("button", { name: "Give access" }).click();
    await expect(owner.page.getByTestId(`access-${memberEmail}`)).toBeVisible();
    await expectAccessible(owner.page);
    await askInChat(page, "What is the merger codename?");
    await expect(page.getByRole("article", { name: "Answer" }).last()).toContainText("Bluebird");
    await page.goto(`/w/${ws}/documents`);
    await expect(page.getByRole("link", { name: "merger" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Upload" })).toHaveCount(0); // viewers cannot upload

    // And taking it away hides the old answer as well.
    await owner.page.getByRole("button", { name: "Remove access for Max" }).click();
    await expect(owner.page.getByTestId(`access-${memberEmail}`)).toHaveCount(0);
    await page.goto(`/w/${ws}/chat`);
    if (testInfo.project.name === "mobile") await page.getByText("Conversation history").click();
    await page.getByRole("navigation", { name: "Conversations" }).getByRole("link", { name: /merger codename/ }).click();
    await expect(page.getByText(/hidden because you no longer have access/)).toBeVisible();
    await expect(page.getByText("Bluebird")).toHaveCount(0);
    await owner.context.close();
    await member.context.close();
  });

  test("managing a document: rename, process again, delete", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Editor");
    const ws = await createWorkspace(context, "Library");
    const id = await addDocument(context, ws, await createCollection(context, ws, "HR"), "handbook.md", HANDBOOK);
    await page.goto(`/w/${ws}/documents/${id}`);
    await page.getByLabel("Title").fill("Employee Handbook");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Employee Handbook" })).toBeVisible();
    await page.getByRole("button", { name: "Process again" }).click();
    await expect(page.getByText("Ready")).toBeVisible();
    await expect(page.getByRole("list", { name: "Passages" }).getByRole("listitem")).toHaveCount(2);
    await page.getByRole("button", { name: "Delete document" }).click();
    await page.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(page.getByText("No documents yet")).toBeVisible();
    await context.close();
  });

  test("the demo workspace answers its sample questions", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Visitor");
    await page.goto("/");
    await page.getByRole("button", { name: "Open the demo workspace" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Demo: Northwind Robotics" })).toBeVisible();
    await expect(page.getByText("This is your private demo workspace.")).toBeVisible();
    await expect(page.getByText("5 documents you can read.")).toBeVisible();
    await expect(page.getByTestId("processing-progress")).toHaveCount(0); // done processing
    await expectAccessible(page);
    await page.getByRole("link", { name: "Ask a question" }).click();
    await page.getByRole("button", { name: "What is the maximum payload of the PickPal robot?" }).click();
    await expect(page.getByRole("article", { name: "Answer" })).toContainText("12 kilograms");
    await expect(page.getByTestId("source-1")).toContainText("PickPal User Guide");
    await context.close();
  });

  test("account settings: name and password", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Before");
    await page.goto("/account");
    await page.getByLabel("Name", { exact: true }).fill("After");
    await page.getByRole("button", { name: "Save profile" }).click();
    await expect(page.getByText("Profile saved.")).toBeVisible();
    await page.getByLabel("Current password").fill("wrong password here");
    await page.getByLabel("New password", { exact: true }).fill("a brand new passphrase");
    await page.getByLabel("Confirm new password").fill("a brand new passphrase");
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByLabel("Current password")).toHaveAttribute("aria-invalid", "true");
    await page.getByLabel("Current password").fill(PASSWORD);
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByText("Password changed. Other devices were signed out.")).toBeVisible();
    await expectAccessible(page);
    await context.close();
  });

  test("the landing page introduces the product and works with the keyboard", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Answers from your company");
    await expectAccessible(page);
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Sign in" })).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  });
});
