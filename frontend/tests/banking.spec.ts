import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { goTo } from "./navigation";
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";
test.use({ screenshot: "off", trace: "off" });
async function scan(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  // Diagnostics intentionally exclude HTML, screenshots and field values.
  expect(result.violations.map(({ id, impact }) => ({ id, impact }))).toEqual([]);
}
async function signIn(page: Page, merchant = "alpha") {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill(`e2e-${merchant}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-browser-password-2026!");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  await expect(page.getByRole("article", { name: "Total operations", exact: true }).locator(".summary-value")).not.toHaveText("—");
}
async function fonts(page: Page) { await page.evaluate(async () => { await document.fonts.ready; }); }
function total(page: Page, label: string) { return page.getByRole("article", { name: label, exact: true }).locator(".summary-value"); }
test.beforeEach(async ({ context, page }) => {
  await context.route("**/*", (route) => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("login is accessible, keyboard friendly and uses a local font without storing credentials", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await fonts(page); await scan(page);
  await page.screenshot({ path: "test-results/banking-a-login-desktop.png", fullPage: true });
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-display-only");
  await page.getByRole("button", { name: "Show password", exact: true }).click();
  await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Hide password", exact: true }).click();
  await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("type", "password");
  await page.getByLabel("Password", { exact: true }).clear();
  await page.setViewportSize({ width: 390, height: 844 });
  await scan(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  await page.screenshot({ path: "test-results/banking-a-login-mobile.png", fullPage: true });
});

test("overview counts real payments and supports direct links and browser history", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  await signIn(page);
  const payments = await (await page.request.get("/api/v1/payments")).json();
  await expect(total(page, "Total operations")).toHaveText(String(payments.length));
  await expect(total(page, "Completed")).toHaveText(String(payments.filter((item: { status: string }) => item.status === "COMPLETED").length));
  await expect(total(page, "In progress")).toHaveText(String(payments.filter((item: { status: string }) => ["PENDING", "PROCESSING"].includes(item.status)).length));
  await expect(total(page, "Confirmed failures")).toHaveText(String(payments.filter((item: { status: string }) => item.status === "FAILED").length));
  await expect(page.getByRole("heading", { name: "Webhook activity", exact: true })).toBeVisible();
  await expect(page.getByText("Loading delivery activity…", { exact: true })).toHaveCount(0);
  await fonts(page); await scan(page);
  await page.screenshot({ path: "test-results/banking-a-overview-desktop.png", fullPage: true });
  const review = payments.find((item: { provider_state: string }) => item.provider_state === "review_required");
  await page.locator(".attention-list").getByRole("link").filter({ hasText: review.merchant_reference }).click();
  await expect(page).toHaveURL(new RegExp(`/reconciliation/${review.id}`));
  await expect(page.locator(".detail-panel")).toContainText("Review required");
  await page.goBack(); await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  await page.goForward(); await expect(page.locator(".detail-panel")).toContainText("Review required");
  await page.reload(); await expect(page.locator(".detail-panel")).toContainText(review.merchant_reference);
  await goTo(page, "Overview"); await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".delivery-preview li")).toHaveCount(3); await fonts(page);
  await page.mouse.move(0, 0);
  await page.screenshot({ path: "test-results/banking-a-overview-mobile.png", fullPage: true });
});

test("uncertain payment creation keeps its draft and idempotency key across navigation", async ({ page }) => {
  await signIn(page); await goTo(page, "Payments");
  const reference = `banking-uncertain-${Date.now()}`, keys: string[] = [];
  await page.route("**/api/v1/payments", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    keys.push(route.request().headers()["idempotency-key"]);
    expect(Boolean(route.request().headers()["x-csrf-token"])).toBe(true);
    const response = await route.fetch();
    return keys.length === 1 ? route.abort("failed") : route.fulfill({ response });
  });
  await page.getByLabel("Merchant reference", { exact: true }).fill(reference);
  await page.getByLabel("Amount", { exact: true }).fill("12.00");
  await page.getByLabel("Customer email", { exact: true }).fill("synthetic@example.com");
  await page.locator("form.payment-form").evaluate((form) => { (form as HTMLFormElement).requestSubmit(); (form as HTMLFormElement).requestSubmit(); });
  await expect(page.getByRole("alert")).toContainText("Creation could not be confirmed");
  expect(keys.length).toBe(1);
  await goTo(page, "Webhooks"); await page.goBack();
  await expect(page.getByLabel("Merchant reference", { exact: true })).toHaveValue(reference);
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("12.00");
  await page.getByRole("button", { name: "Create payment", exact: true }).click();
  await expect(page.locator(".payment-form .form-confirmation")).toContainText("Payment saved");
  expect(keys.length).toBe(2); expect(new Set(keys).size).toBe(1);
  const records = await (await page.request.get("/api/v1/payments")).json();
  expect(records.filter((item: { merchant_reference: string }) => item.merchant_reference === reference).length).toBe(1);
});

test("navigation, zoom and text spacing remain usable at narrow widths", async ({ page }) => {
  await signIn(page);
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    await scan(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  }
  await page.getByRole("button", { name: "Open workspace navigation", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Navigation", exact: true })).toBeVisible();
  await scan(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Open workspace navigation", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Open workspace navigation", exact: true }).click();
  await page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("link", { name: "Payments", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Payments", exact: true })).toBeVisible();
  await expect(page.locator("#main-content")).toBeFocused();
  await goTo(page, "Overview");
  await page.addStyleTag({ content: "* { line-height:1.5!important; letter-spacing:.12em!important; word-spacing:.16em!important; } p { margin-bottom:2em!important; }" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
});

test("loading, empty and failed reads never fabricate zero metrics and recover safely", async ({ page }) => {
  let response: "loading" | "empty" | "failure" | "normal" = "loading";
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/v1/payments", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    if (response === "loading") await held;
    return response === "normal" ? route.continue() : route.fulfill({ status: response === "failure" ? 503 : 200, contentType: "application/json", body: response === "failure" ? '{"detail":"Synthetic private error"}' : "[]" });
  });
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("e2e-alpha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-browser-password-2026!");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("status", { name: "Loading recent payments", exact: true })).toBeVisible();
  await expect(total(page, "Total operations")).toHaveText("—");
  await expect(page.locator(".delivery-preview li")).toHaveCount(3); await fonts(page);
  await page.screenshot({ path: "test-results/banking-a-overview-loading.png", fullPage: true });
  response = "failure"; release();
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(page.getByText("Updates interrupted · awaiting a confirmed read", { exact: true })).toBeVisible();
  await expect(total(page, "Total operations")).toHaveText("—");
  await expect(page.locator("body")).not.toContainText("Synthetic private error");
  await scan(page);
  await page.screenshot({ path: "test-results/banking-a-overview-error.png", fullPage: true });
  response = "empty"; await page.getByRole("button", { name: "Retry reading operations", exact: true }).click();
  await expect(total(page, "Total operations")).toHaveText("0");
  await expect(page.getByRole("heading", { name: "Your first operation starts here", exact: true })).toBeVisible();
  await scan(page); await fonts(page);
  await page.screenshot({ path: "test-results/banking-a-overview-empty.png", fullPage: true });
  response = "failure";
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable", { timeout: 10000 });
  await expect(page.getByText("Updates interrupted · last confirmed data shown", { exact: true })).toBeVisible();
  await expect(total(page, "Total operations")).toHaveText("0");
  response = "normal";
  await expect(total(page, "Total operations")).not.toHaveText("0", { timeout: 10000 });
});

test("merchant changes discard drafts and foreign direct links disclose no operation", async ({ page }) => {
  await signIn(page);
  const records = await (await page.request.get("/api/v1/payments")).json();
  const foreign = records.find((item: { merchant_reference: string }) => item.merchant_reference === "stripe-completed");
  await goTo(page, "Payments");
  await page.getByLabel("Merchant reference", { exact: true }).fill("merchant-alpha-private-draft");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await signIn(page, "beta"); await goTo(page, "Payments");
  await expect(page.getByLabel("Merchant reference", { exact: true })).toHaveValue("");
  await page.goto(`/#/payments/${foreign.id}`);
  await expect(page.getByRole("heading", { name: "Payment not found", exact: true })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("stripe-completed");
  expect((await page.request.get(`/api/v1/payments/${foreign.id}`)).status()).toBe(404);
  const denied = await page.request.post("/api/v1/payments", { data: { merchant_reference: "blocked-banking", amount: "12.00", currency: "EUR", customer_email: "synthetic@example.com" } });
  expect(denied.status()).toBe(403);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});

test("overview reads only needed resources and links to merchant-scoped webhook activity", async ({ page }) => {
  let details = 0;
  page.on("request", (request) => { if (/\/payments\/[^/]+\/(?:events|processing)$/.test(new URL(request.url()).pathname)) details++; });
  await signIn(page);
  await expect(page.getByText("Loading delivery activity…", { exact: true })).toHaveCount(0);
  expect(details).toBe(0);
  const records = await (await page.request.get("/api/v1/webhook-endpoints")).json();
  const enabled = records.filter((item: { enabled: boolean }) => item.enabled).length;
  await expect(page.locator(".endpoint-counts")).toContainText(`${enabled} enabled`);
  const selected = await page.getByLabel("Endpoint", { exact: true }).inputValue();
  await page.getByRole("link", { name: "View delivery history", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/webhooks/${selected}$`));
  await expect(page.locator(".webhook-endpoint-list li.selected")).toContainText(records.find((item: { id: string }) => item.id === selected).url);
  await scan(page);
  await goTo(page, "Payments"); await scan(page);
});

test("a payment response received after navigation never redirects the user or duplicates creation", async ({ page }) => {
  await signIn(page); await goTo(page, "Payments");
  let release: () => void = () => {}, committed = false, calls = 0;
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/v1/payments", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    calls++; const response = await route.fetch(); committed = true; await held;
    await route.fulfill({ response });
  });
  const reference = `banking-late-${Date.now()}`;
  await page.getByLabel("Merchant reference", { exact: true }).fill(reference);
  await page.getByLabel("Amount", { exact: true }).fill("12.00");
  await page.getByLabel("Customer email", { exact: true }).fill("synthetic@example.com");
  await page.getByRole("button", { name: "Create payment", exact: true }).click();
  await expect.poll(() => committed).toBe(true);
  await goTo(page, "Webhooks"); release();
  await expect(page.getByRole("heading", { name: "Your endpoints", exact: true })).toBeVisible();
  await goTo(page, "Payments");
  await expect(page.locator(".payment-form .form-confirmation")).toContainText("Payment saved");
  expect(calls).toBe(1);
  const records = await (await page.request.get("/api/v1/payments")).json();
  expect(records.filter((item: { merchant_reference: string }) => item.merchant_reference === reference).length).toBe(1);
});


test("an authenticated direct link survives login while logout clears prior navigation", async ({ page }) => {
  await signIn(page);
  const records = await (await page.request.get("/api/v1/payments")).json();
  const payment = records.find((item: { merchant_reference: string }) => item.merchant_reference === "stripe-completed");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page).toHaveURL(/#\/overview$/);
  await page.goto(`/#/payments/${payment.id}`);
  await page.getByLabel("Email", { exact: true }).fill("e2e-alpha@example.com");
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-browser-password-2026!");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.locator(".detail-panel")).toContainText("stripe-completed");
  await expect(page).toHaveURL(new RegExp(`/payments/${payment.id}$`));
});
