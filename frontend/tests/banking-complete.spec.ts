import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { goTo } from "./navigation";
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";
test.use({ screenshot: "off", trace: "off" });
async function signIn(page: Page) {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("e2e-alpha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-browser-password-2026!");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
}
async function scan(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map(({ id, impact }) => ({ id, impact }))).toEqual([]);
}
async function capture(page: Page, name: string, fullPage = true) {
  // Refuse to capture any secret view, even when its input is masked.
  expect(await page.locator("[data-sensitive]").count()).toBe(0);
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
  await page.evaluate(async () => { await document.fonts.ready; await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))); document.getElementById("main-content")?.focus({ preventScroll: true }); window.scrollTo(0, 0); });
  await page.screenshot({ path: `test-results/banking-b-${name}.png`, fullPage });
}
test.beforeEach(async ({ context, page }) => {
  await context.route("**/*", (route) => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  page.on("dialog", (dialog) => dialog.accept());
  await page.emulateMedia({ reducedMotion: "reduce" });
});
test("search uses real merchant records, preserves selection and never exposes search text in the URL", async ({ page }) => {
  await signIn(page); await goTo(page, "Payments");
  const records = await (await page.request.get("/api/v1/payments")).json();
  const target = records.find((r: { merchant_reference: string }) => r.merchant_reference === "stripe-completed");
  await page.getByRole("searchbox", { name: "Search payments", exact: true }).fill(target.provider_reference);
  await expect(page.getByRole("button", { name: "View payment stripe-completed", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "View payment stripe-failed", exact: true })).toHaveCount(0);
  expect(page.url().includes(target.provider_reference)).toBe(false);
  await page.getByRole("button", { name: "View payment stripe-completed", exact: true }).click();
  await page.getByRole("link", { name: "Read selected details", exact: true }).click();
  await expect(page.locator("#payment-detail")).toBeFocused();
  await goTo(page, "Account"); await page.goBack();
  await expect(page.getByRole("searchbox", { name: "Search payments", exact: true })).toHaveValue(target.provider_reference);
  await page.getByRole("searchbox", { name: "Search payments", exact: true }).fill("no-synthetic-record");
  await expect(page.locator(".empty-state-cell")).toContainText("No payments match");
  await expect(page.getByText("The selected operation is outside the current filter or search.", { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("searchbox", { name: "Search payments", exact: true })).toHaveValue("");
});
test("reconciliation separates uncertainty from terminal outcomes and has no financial mutation action", async ({ page }) => {
  await signIn(page); await goTo(page, "Reconciliation");
  await expect(page.getByRole("heading", { name: "Reconciliation", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "View payment stripe-unknown", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "View payment stripe-review", exact: true })).toBeVisible();
  for (const reference of ["stripe-completed", "stripe-failed"]) await expect(page.getByRole("button", { name: `View payment ${reference}`, exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "View payment historical-unclassified", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "View payment stripe-review", exact: true }).click();
  await expect(page.locator(".detail-panel")).toContainText("not a confirmed payment failure");
  await expect(page.locator(".detail-panel")).toContainText("Worker queue history");
  await expect(page.getByRole("button", { name: /charge|resolve|retry payment|create payment/i })).toHaveCount(0);
  await page.reload(); await expect(page.locator(".detail-panel")).toContainText("stripe-review");
  await page.getByRole("button", { name: "UNKNOWN", exact: true }).click();
  await expect(page.getByRole("button", { name: "View payment stripe-unknown", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "View payment stripe-review", exact: true })).toHaveCount(0);
});
test("account displays only identity context and revokes its session without showing tokens", async ({ page }) => {
  await signIn(page); const session = await (await page.request.get("/api/v1/auth/session")).json();
  await goTo(page, "Account");
  await expect(page.getByRole("heading", { name: "Account", exact: true })).toBeVisible();
  await expect(page.locator(".metadata-list")).toContainText(session.merchant_id);
  expect(!(await page.locator("body").innerText()).includes(session.csrf_token)).toBe(true);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  await page.getByRole("button", { name: "Sign out of this session", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  expect((await page.request.get("/api/v1/payments")).status()).toBe(401);
  expect(!(await page.locator("body").innerText()).includes(session.merchant_id)).toBe(true);
});
test("all operation views reflow at desktop, tablet and mobile widths and meet automated accessibility checks", async ({ page }) => {
  test.setTimeout(60000);
  await signIn(page);
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const section of ["Payments", "Reconciliation", "Webhooks", "Account"] as const) {
      await goTo(page, section);
      await expect(page.getByRole("heading", { name: section, exact: true })).toBeVisible();
      await scan(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    }
  }
  await page.addStyleTag({ content: "*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important}p{margin-bottom:2em!important}" });
  for (const section of ["Payments", "Reconciliation", "Webhooks", "Account"] as const) {
    await goTo(page, section);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  }
});
test("invalid payment fields never submit and a draft survives every workspace section", async ({ page }) => {
  await signIn(page); await goTo(page, "Payments"); let posts = 0;
  page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/v1/payments")) posts++; });
  await page.getByLabel("Merchant reference", { exact: true }).fill("synthetic-invalid");
  await page.getByLabel("Amount", { exact: true }).fill("-0.01");
  await page.getByLabel("Customer email", { exact: true }).fill("invalid-email");
  await page.getByRole("button", { name: "Create payment", exact: true }).click();
  expect(await page.locator("form.payment-form").evaluate((form) => (form as HTMLFormElement).checkValidity())).toBe(false);
  expect(posts).toBe(0); await scan(page);
  for (const section of ["Reconciliation", "Webhooks", "Account", "Payments"] as const) await goTo(page, section);
  await expect(page.getByLabel("Merchant reference", { exact: true })).toHaveValue("synthetic-invalid");
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("-0.01");
});
test("reload after an uncertain creation never replays a POST or implies a completed payment", async ({ page }) => {
  await signIn(page); await goTo(page, "Payments"); const reference = `synthetic-reload-${Date.now()}`; let posts = 0;
  await page.route("**/api/v1/payments", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    posts++; await route.fetch(); return route.abort("failed");
  });
  await page.getByLabel("Merchant reference", { exact: true }).fill(reference);
  await page.getByLabel("Amount", { exact: true }).fill("12.00");
  await page.getByLabel("Customer email", { exact: true }).fill("synthetic@example.com");
  await page.getByRole("button", { name: "Create payment", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Creation could not be confirmed");
  await page.reload(); await expect(page.getByLabel("Merchant reference", { exact: true })).toHaveValue("");
  expect(posts).toBe(1);
  const records = await (await page.request.get("/api/v1/payments")).json();
  expect(records.filter((r: { merchant_reference: string }) => r.merchant_reference === reference).length).toBe(1);
});
test("final desktop and mobile captures contain synthetic records and no secret view", async ({ page }) => {
  test.setTimeout(60000); await signIn(page); await page.setViewportSize({ width: 1440, height: 1100 });
  await expect(page.locator(".delivery-preview li")).toHaveCount(3);
  await capture(page, "overview-desktop");
  await goTo(page, "Payments"); await page.getByRole("searchbox", { name: "Search payments", exact: true }).fill("stripe");
  await page.getByRole("button", { name: "View payment stripe-unknown", exact: true }).click();
  await expect(page.locator(".detail-panel")).toContainText("Result not confirmed"); await capture(page, "payments-desktop");
  await goTo(page, "Reconciliation"); await page.getByRole("button", { name: "View payment stripe-review", exact: true }).click(); await capture(page, "reconciliation-desktop");
  await goTo(page, "Webhooks"); await expect(page.getByRole("button", { name: "Next deliveries", exact: true })).toBeEnabled(); await capture(page, "webhooks-desktop", false);
  await goTo(page, "Account"); await capture(page, "account-desktop", false);
  await page.setViewportSize({ width: 390, height: 844 });
  await goTo(page, "Overview"); await expect(page.locator(".delivery-preview li")).toHaveCount(3); await capture(page, "overview-mobile");
  await goTo(page, "Payments"); await page.getByRole("searchbox", { name: "Search payments", exact: true }).fill("stripe-unknown"); await expect(page.locator(".detail-panel")).toContainText("stripe-unknown"); await capture(page, "payments-mobile");
  await goTo(page, "Webhooks"); await expect(page.getByRole("button", { name: "Next deliveries", exact: true })).toBeEnabled(); await capture(page, "webhooks-mobile");
});
test("one-time HMAC view remains accessible and never persists or leaks to metadata, logs or captures", async ({ page }) => {
  const logs: string[] = []; page.on("console", (m) => logs.push(m.text()));
  await signIn(page); await goTo(page, "Webhooks");
  await page.getByLabel("HTTPS endpoint URL", { exact: true }).fill(`https://receiver.example.com/synthetic-ui-${Date.now()}`);
  const pending = page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith("/api/v1/webhook-endpoints"));
  await page.getByRole("button", { name: "Register endpoint", exact: true }).click();
  const credential = await (await pending).json();
  await expect(page.getByRole("dialog", { name: "New signing secret — one-time view", exact: true })).toBeVisible();
  await scan(page);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  expect(!page.url().includes(credential.secret)).toBe(true);
  await page.keyboard.press("Escape"); await expect(page.locator("[data-sensitive]")).toHaveCount(0);
  const response = await page.request.get(`/api/v1/webhook-endpoints/${credential.id}`);
  expect(response.headers()["cache-control"].includes("no-store")).toBe(true);
  expect(!(await response.text()).includes(credential.secret)).toBe(true);
  expect(!logs.some((line) => line.includes(credential.secret))).toBe(true);
  await goTo(page, "Account"); await goTo(page, "Webhooks");
  await expect(page.locator("[data-sensitive]")).toHaveCount(0);
});
