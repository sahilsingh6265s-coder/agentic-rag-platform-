import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";

async function capture(page: Page, name: string) {
  if (process.env.E2E_SCREENSHOT_DIR) {
    await page.screenshot({ path: join(process.env.E2E_SCREENSHOT_DIR, `${name}.png`), fullPage: true, animations: "disabled" });
  }
}

test("grounded chat, execution trace, history and independent visitors", async ({ page, browser, baseURL }) => {
  const question = "What are the company password requirements?";
  await page.goto("/");
  await expect(page.getByText("Mock mode")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "IT support question" })).toBeEnabled();
  await page.getByRole("radio", { name: /TF-IDF/ }).check();
  await page.getByRole("button", { name: /Password policy/ }).click();
  await expect(page.getByRole("textbox", { name: "IT support question" })).toHaveValue(question);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("1 saved turn", { exact: true })).toBeVisible({ timeout: 85_000 });
  await expect(page.getByText("Cybersecurity Baseline", { exact: true })).toBeVisible();
  await page.getByText("Agent trace").click();
  await expect(page.getByText("Knowledge retrieval", { exact: true }).first()).toBeVisible();
  await page.getByText("Agent trace").click();
  await capture(page, "ai-copilot");
  await page.reload();
  await expect(page.getByText(question, { exact: true })).toBeVisible();
  await expect(page.getByRole("radio", { name: /TF-IDF/ })).toBeChecked();

  const other = await browser.newContext({ baseURL });
  try {
    const visitor = await other.newPage();
    await visitor.goto("/");
    await expect(visitor.getByRole("textbox", { name: "IT support question" })).toBeEnabled();
    await expect(visitor.getByText("How can I help?")).toBeVisible();
    await expect(visitor.getByText("1 saved turn", { exact: true })).toHaveCount(0);
  } finally { await other.close(); }
});

test("ticket approval recovery, rejection, audit history and replay", async ({ page, browser, baseURL }) => {
  const description = "Replace the fictional monitor in Room A";
  await page.goto("/operations");
  await expect(page.getByText("3 matching tickets")).toBeVisible();
  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByLabel("Description").fill(description);
  await page.getByLabel("Category").fill("hardware");
  await page.getByRole("button", { name: "Request approval" }).click();
  await expect(page.getByRole("region", { name: "Pending approval" })).toBeVisible();
  await expect(page.getByText("3 matching tickets")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("region", { name: "Pending approval" })).toBeVisible();
  const response = page.waitForResponse((entry) => /\/approvals\/[a-f0-9]{64}$/.test(entry.url()) && entry.request().method() === "POST");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  const approval = await response;
  expect(approval.ok()).toBeTruthy();
  await expect(page.getByText("4 matching tickets")).toBeVisible();
  const replay = await page.request.post(approval.url(), { headers: { Origin: baseURL! }, data: { approved: true } });
  expect(replay.status()).toBe(409);
  await page.getByRole("button", { name: description }).click();
  await expect(page.getByText("Create ticket", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Update", exact: true }).click();
  await page.getByRole("combobox", { name: "Status", exact: true }).selectOption("Resolved");
  await page.getByRole("button", { name: "Request approval" }).click();
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByRole("region", { name: "Pending approval" })).toHaveCount(0);
  await expect(page.getByText(/declined|rejected/i)).toBeVisible();
  await page.getByRole("button", { name: "Check service health" }).click();
  await expect(page.getByText("Degraded - investigating")).toBeVisible({ timeout: 45_000 });
  await capture(page, "operations-intelligence");

  const other = await browser.newContext({ baseURL });
  try {
    const visitor = await other.newPage();
    await visitor.goto("/operations");
    await expect(visitor.getByText("3 matching tickets")).toBeVisible();
    await expect(visitor.getByRole("button", { name: description })).toHaveCount(0);
  } finally { await other.close(); }
});

test("evaluation views and versioned downloads on desktop and mobile", async ({ page }) => {
  await page.goto("/evaluation");
  await expect(page.getByRole("heading", { name: "Retrieval comparison" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "98.33%", exact: true })).toBeVisible();
  await capture(page, "ai-evaluation-analytics");
  await page.getByLabel("Dataset").selectOption("development");
  await expect(page.getByRole("heading", { name: "Retrieval comparison" })).toBeVisible();
  await page.getByRole("button", { name: "Show historical results" }).click();
  await expect(page.getByText("60 questions", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Answers & security" }).click();
  await expect(page.getByRole("heading", { name: "Workflow and security evaluation" })).toBeVisible();
  await page.getByRole("button", { name: "Latency" }).click();
  await expect(page.getByRole("heading", { name: "Measured latency" })).toBeVisible();
  await page.getByRole("button", { name: "Case analysis" }).click();
  await expect(page.getByRole("checkbox", { name: "Failed only" })).toBeChecked();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("link", { name: "Case CSV" }).click();
  expect((await downloaded).suggestedFilename()).toBe("development-mock.csv");
  await page.getByLabel("Report provider").selectOption("groq");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("unavailable");
  await page.getByLabel("Report provider").selectOption("mock");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "Case analysis", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("proxy enforces session, same-origin writes and safe errors", async ({ request, baseURL }) => {
  const live = await request.get("/api/demo/health/ready");
  expect(await live.json()).toEqual({ status: "ready" });
  const visitor = await request.get("/api/demo/tickets");
  expect(visitor.status()).toBe(401);
  const forged = await request.post("/api/demo/sessions", { headers: { Origin: "https://example.com" } });
  expect(forged.status()).toBe(403);
  const created = await request.post("/api/demo/sessions", { headers: { Origin: baseURL! } });
  expect(created.status()).toBe(201);
  expect(created.headers()["set-cookie"]).toMatch(/HttpOnly.*SameSite=Strict/i);
  expect(await created.json()).not.toHaveProperty("token");
  const oversized = await request.post("/api/demo/chat", { headers: { Origin: baseURL! }, data: { query: "x".repeat(20_000) } });
  expect(oversized.status()).toBe(413);
  const invalid = await request.post("/api/demo/chat", { headers: { Origin: baseURL! }, data: { query: "unsafe input", retrieval_mode: "wrong" } });
  expect(invalid.status()).toBe(422);
  expect(await invalid.text()).not.toContain("unsafe input");
});

test("a request timeout leaves the chat draft available", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "IT support question" });
  await expect(input).toBeEnabled();
  await page.route("**/api/demo/chat", (route) => route.fulfill({ status: 504, json: {
    code: "request_timeout", message: "The request timed out. Refresh saved activity before retrying.",
  } }));
  await input.fill("How do I request a laptop?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Refresh saved activity");
  await expect(input).toHaveValue("How do I request a laptop?");
  await expect(input).toBeEnabled();
});
