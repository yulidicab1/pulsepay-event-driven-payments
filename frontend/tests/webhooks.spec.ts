import { goTo } from "./navigation";
import { expect, test, type Page } from "@playwright/test";

// The pinned runner otherwise attaches a DOM snapshot to failure diagnostics.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";
// Secret views must never enter failure screenshots or Playwright traces.
test.use({ screenshot: "off", trace: "off" });
test.beforeEach(async ({ context, page }) => {
  await context.route("**/*", (route) => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  page.on("dialog", (dialog) => dialog.accept());
  await page.emulateMedia({ reducedMotion: "reduce" });
});
async function signIn(page: Page, merchant = "alpha") {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill(`e2e-${merchant}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill("Synthetic-browser-password-2026!");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await goTo(page, "Webhooks");
  await expect(page.getByRole("heading", { name: "Your endpoints", exact: true })).toBeVisible();
  await expect(page.getByText("Loading endpoints…", { exact: true })).toHaveCount(0);
}
function endpointRow(page: Page, path: string) { return page.locator(".webhook-endpoint-list li").filter({ hasText: `https://receiver.example.com/${path}` }); }
async function register(page: Page, path: string) {
  await page.getByLabel("HTTPS endpoint URL", { exact: true }).fill(`https://receiver.example.com/${path}`);
  const response = page.waitForResponse((response) => response.url().endsWith("/api/v1/webhook-endpoints") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Register endpoint", exact: true }).click();
  const credential = await (await response).json();
  await expect(page.getByRole("dialog")).toBeVisible();
  return credential as { id: string; version: string; secret: string };
}
async function activate(page: Page) {
  await page.getByLabel("I have securely configured the receiver with this secret.").check();
  await page.getByRole("button", { name: "Activate signing key", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}
async function credentials(page: Page) {
  const session = await (await page.request.get("/api/v1/auth/session")).json();
  return { Origin: new URL(page.url()).origin, "X-CSRF-Token": session.csrf_token };
}

test("register, one-time reveal, activation, subscription editing and pause", async ({ page }) => {
  const logs: string[] = []; page.on("console", (message) => logs.push(message.text()));
  await signIn(page);
  const path = `panel-${Date.now()}`;
  const credential = await register(page, path);
  const input = page.getByLabel("Signing secret", { exact: true });
  expect(await input.inputValue() === credential.secret).toBe(true);
  await expect(input).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show secret", exact: true }).click();
  await expect(input).toHaveAttribute("type", "text");
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  // Simulate denied clipboard permission without touching the user's clipboard.
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { value: { writeText: async () => { throw new Error("Synthetic clipboard denial"); } } }));
  await page.getByRole("button", { name: "Copy secret", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("status")).toContainText("Clipboard unavailable");
  await activate(page);
  await expect(page.getByLabel("Signing secret", { exact: true })).toHaveCount(0);
  const row = endpointRow(page, path);
  await row.getByRole("button", { name: "Enable endpoint", exact: true }).click();
  await expect(row.getByRole("button", { name: "Pause endpoint", exact: true })).toBeEnabled();
  await row.getByRole("button", { name: "Edit subscriptions", exact: true }).click();
  await expect(page.getByLabel("HTTPS endpoint URL", { exact: true })).toHaveAttribute("readonly", "");
  await page.getByLabel("payment.failed", { exact: true }).uncheck();
  await page.getByRole("button", { name: "Save subscriptions", exact: true }).click();
  await expect(row).not.toContainText("payment.failed");
  await row.getByRole("button", { name: "Pause endpoint", exact: true }).click();
  await expect(row.getByRole("button", { name: "Enable endpoint", exact: true })).toBeEnabled();
  const metadata = await page.request.get(`/api/v1/webhook-endpoints/${credential.id}`);
  expect(!(await metadata.text()).includes(credential.secret)).toBe(true);
  expect(!logs.some((line) => line.includes(credential.secret))).toBe(true);
});

test("HMAC rotation keeps the active key until activation and supports emergency revocation", async ({ page }) => {
  await signIn(page);
  const path = `rotation-${Date.now()}`;
  const original = await register(page, path); await activate(page);
  const row = endpointRow(page, path);
  await row.getByRole("button", { name: "Rotate signing secret", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  const next = await page.getByLabel("Signing secret", { exact: true }).inputValue();
  expect(next !== original.secret).toBe(true);
  const pending = await (await page.request.get(`/api/v1/webhook-endpoints/${original.id}`)).json();
  expect(pending.active_version === original.version && pending.pending_version !== original.version).toBe(true);
  await expect(page.getByLabel("Previous key overlap")).toHaveValue("86400");
  await activate(page);
  await row.getByRole("button", { name: "Rotate signing secret", exact: true }).click();
  await page.getByLabel("Previous key overlap").selectOption("0");
  await activate(page);
  const active = await (await page.request.get(`/api/v1/webhook-endpoints/${original.id}`)).json();
  expect(active.active_version !== pending.active_version && active.pending_version === null).toBe(true);
  expect(!JSON.stringify(active).includes(next)).toBe(true);
});

test("lost create response is reconciled without automatic resubmission; pending key is replaced explicitly", async ({ page }) => {
  await signIn(page);
  let requests = 0;
  await page.route("**/api/v1/webhook-endpoints", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    requests++;
    await route.fetch(); return route.abort("failed");
  });
  const path = `uncertain-${Date.now()}`;
  await page.getByLabel("HTTPS endpoint URL", { exact: true }).fill(`https://receiver.example.com/${path}`);
  await page.getByRole("form", { name: "Register webhook endpoint" }).evaluate((form) => {
    (form as HTMLFormElement).requestSubmit(); (form as HTMLFormElement).requestSubmit();
  });
  await expect(page.getByRole("alert")).toContainText("could not be confirmed");
  expect(requests).toBe(1);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const row = endpointRow(page, path);
  await expect(row.getByRole("button", { name: "Replace pending secret", exact: true })).toBeEnabled();
  await page.unroute("**/api/v1/webhook-endpoints");
  await row.getByRole("button", { name: "Replace pending secret", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Close and forget secret", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await row.getByRole("button", { name: "Replace pending secret", exact: true }).click();
  await activate(page);
});

test("paginated deliveries and attempts preserve event identity on manual retry", async ({ page }) => {
  await signIn(page);
  await endpointRow(page, "history").getByRole("button", { name: /delivery history/ }).click();
  await expect(page.getByRole("button", { name: "Next deliveries", exact: true })).toBeEnabled();
  const records = await (await page.request.get("/api/v1/webhook-endpoints")).json();
  const endpoint = records.find((item: { url: string }) => item.url.endsWith("/history"));
  const deliveries = await (await page.request.get(`/api/v1/webhook-endpoints/${endpoint.id}/deliveries`)).json();
  const failed = deliveries.find((item: { attempts: number }) => item.attempts === 12);
  expect(Boolean(failed)).toBe(true);
  const row = page.locator("tbody tr").filter({ hasText: failed.event_id });
  await row.getByRole("button", { name: /view attempts/ }).click();
  await expect(page.getByRole("button", { name: "Next attempts", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Next attempts", exact: true }).click();
  await expect(page.getByRole("list", { name: "Attempt history" })).toContainText("Attempt 12");
  await expect(page.getByRole("list", { name: "Attempt history" })).toContainText("Receiver returned a non-success HTTP status.");
  await expect(page.getByRole("list", { name: "Attempt history" })).not.toContainText("No acknowledgement confirmed.");
  await row.getByRole("button", { name: "Retry same event", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("same event is queued");
  await expect(row).toContainText("Acknowledged", { timeout: 12000 });
  const after = await (await page.request.get(`/api/v1/webhook-endpoints/${endpoint.id}/deliveries`)).json();
  const retried = after.find((item: { id: string }) => item.id === failed.id);
  expect(retried.event_id === failed.event_id && retried.attempts === 13).toBe(true);
  const acknowledged = page.getByRole("list", { name: "Attempt history" }).getByRole("listitem").filter({ hasText: "Attempt 13" });
  await expect(acknowledged).toContainText("DELIVERED");
  await expect(acknowledged).toContainText("HTTP 204");
  await expect(acknowledged).not.toContainText("No acknowledgement confirmed.");
  const payment = await (await page.request.get(`/api/v1/payments/${failed.payment_id}`)).json();
  expect(payment.status).toBe("COMPLETED");
  await page.getByRole("button", { name: "Next deliveries", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "deliveries pagination" })).toContainText("Page 2");
  await expect(page.getByRole("heading", { name: "Delivery attempts", exact: true })).toHaveCount(0);
});

test("foreign endpoint, rotation, settings, deliveries and attempts are inaccessible; CSRF is mandatory", async ({ page, browser }) => {
  await signIn(page);
  const own = (await (await page.request.get("/api/v1/webhook-endpoints")).json())[0];
  const deliveries = await (await page.request.get(`/api/v1/webhook-endpoints/${own.id}/deliveries`)).json();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await signIn(page, "beta");
  const headers = await credentials(page);
  for (const suffix of ["", "/deliveries"]) expect((await page.request.get(`/api/v1/webhook-endpoints/${own.id}${suffix}`)).status()).toBe(404);
  for (const [action, data] of [["settings", { enabled: false }], ["rotate", {}], ["activate", { version: own.active_version }]] as const) {
    expect((await page.request.post(`/api/v1/webhook-endpoints/${own.id}/${action}`, { headers, data })).status()).toBe(404);
  }
  expect((await page.request.get(`/api/v1/webhook-endpoints/deliveries/${deliveries[0].id}/attempts`)).status()).toBe(404);
  expect((await page.request.post(`/api/v1/webhook-endpoints/deliveries/${deliveries[0].id}/retry`, { headers })).status()).toBe(404);
  const beta = (await (await page.request.get("/api/v1/webhook-endpoints")).json())[0];
  expect((await page.request.post(`/api/v1/webhook-endpoints/${beta.id}/rotate`, { data: {} })).status()).toBe(403);
  await expect(page.locator(".webhook-endpoint-list")).not.toContainText("/history");
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  const anonymous = await browser.newContext();
  expect((await anonymous.request.get(new URL("/api/v1/webhook-endpoints", page.url()).toString())).status()).toBe(401);
  await anonymous.close();
});

test("read failures retain confirmed data and recover without overlapping polling", async ({ page }) => {
  await signIn(page);
  let failing = true, inFlight = 0, maximum = 0;
  await page.route("**/api/v1/webhook-endpoints", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    inFlight++; maximum = Math.max(maximum, inFlight);
    try {
      if (failing) return await route.fulfill({ status: 503, body: "Synthetic private server detail" });
      await new Promise((resolve) => setTimeout(resolve, 4500));
      await route.continue();
    } finally { inFlight--; }
  });
  await expect(page.getByRole("alert")).toContainText("Last confirmed data", { timeout: 10000 });
  await expect(endpointRow(page, "history")).toBeVisible();
  await expect(page.locator("body")).not.toContainText("Synthetic private server detail");
  failing = false;
  await expect(page.getByRole("alert")).toHaveCount(0, { timeout: 14000 });
  expect(maximum).toBe(1);
});

test("session expiration discards the one-time view and ignores obsolete responses", async ({ page }) => {
  await signIn(page);
  const credential = await register(page, `expiry-${Date.now()}`);
  await page.route("**/api/v1/webhook-endpoints", (route) => route.request().method() === "GET" ? route.fulfill({ status: 401, body: '{"detail":"Authentication required"}' }) : route.continue());
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible({ timeout: 10000 });
  expect(!(await page.locator("body").textContent())?.includes(credential.secret)).toBe(true);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});

test("keyboard and mobile layout expose clear empty states without page overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "beta");
  const path = `mobile-${Date.now()}`;
  await page.getByLabel("HTTPS endpoint URL", { exact: true }).focus();
  await expect(page.getByLabel("HTTPS endpoint URL", { exact: true })).toBeFocused();
  await page.keyboard.type(`https://receiver.example.com/${path}`);
  await page.getByRole("button", { name: "Register endpoint", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(await page.evaluate(() => document.querySelector("dialog")?.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await endpointRow(page, path).getByRole("button", { name: /delivery history/ }).click();
  await expect(page.getByText("No deliveries yet.", { exact: false })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "test-results/webhooks-mobile.png", fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.screenshot({ path: "test-results/webhooks-desktop.png", fullPage: true });
});


test("lost activation response is confirmed by metadata without repeating the mutation", async ({ page }) => {
  await signIn(page);
  const path = `activation-${Date.now()}`;
  const created = await register(page, path);
  let requests = 0;
  await page.route(`**/api/v1/webhook-endpoints/${created.id}/activate`, async (route) => {
    requests++; await route.fetch(); return route.abort("failed");
  });
  await page.getByLabel("I have securely configured the receiver with this secret.").check();
  await page.getByRole("button", { name: "Activate signing key", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 10000 });
  await expect(page.getByRole("status")).toContainText("Activation confirmed from the server");
  expect(requests).toBe(1);
  await expect(endpointRow(page, path)).toContainText("Signing key active");
});

test("a new payment emits one stable event and an uncertain delivery recovers without another payment", async ({ page }) => {
  await signIn(page);
  const endpoints = await (await page.request.get("/api/v1/webhook-endpoints")).json();
  const endpoint = endpoints.find((item: { url: string }) => item.url.endsWith("/history"));
  await goTo(page, "Payments");
  const reference = `lost-webhook-${Date.now()}`;
  await page.getByLabel("Merchant reference", { exact: true }).fill(reference);
  await page.getByLabel("Amount", { exact: true }).fill("12.00");
  await page.getByLabel("Customer email", { exact: true }).fill("synthetic@example.com");
  await page.getByRole("button", { name: "Create payment", exact: true }).click();
  await expect(page.getByText("Payment saved. Follow its status in the payment list.", { exact: true })).toBeVisible();
  await expect(page.locator(".detail-panel").getByRole("heading", { name: reference, exact: true })).toBeVisible();
  await expect(page.locator(".detail-panel .status-completed").first()).toBeVisible({ timeout: 12000 });
  const payments = await (await page.request.get("/api/v1/payments")).json();
  const payment = payments.find((item: { merchant_reference: string }) => item.merchant_reference === reference);
  let eventId: string | null = null;
  await expect.poll(async () => {
    const records = await (await page.request.get(`/api/v1/webhook-endpoints/${endpoint.id}/deliveries`)).json();
    const matches = records.filter((item: { payment_id: string }) => item.payment_id === payment.id);
    if (matches.length !== 1) return false;
    if (eventId) expect(matches[0].event_id).toBe(eventId);
    eventId = matches[0].event_id;
    return matches[0].status === "COMPLETED" && matches[0].attempts === 2;
  }, { timeout: 12000 }).toBe(true);
  await goTo(page, "Webhooks");
  await endpointRow(page, "history").getByRole("button", { name: /delivery history/ }).click();
  const row = page.locator("tbody tr").filter({ hasText: eventId! });
  await expect(row).toContainText("Acknowledged");
  await row.getByRole("button", { name: /view attempts/ }).click();
  await expect(page.getByRole("list", { name: "Attempt history" })).toContainText("Attempt 2");
  await expect(page.getByRole("list", { name: "Attempt history" })).toContainText("RETRY");
  const history = page.getByRole("list", { name: "Attempt history" });
  await expect(history.getByRole("listitem").filter({ hasText: "Attempt 1" })).toContainText("No acknowledgement confirmed.");
  await expect(history.getByRole("listitem").filter({ hasText: "Attempt 2" })).not.toContainText("No acknowledgement confirmed.");
  const remaining = await (await page.request.get("/api/v1/payments")).json();
  expect(remaining.filter((item: { merchant_reference: string }) => item.merchant_reference === reference).length).toBe(1);
});
