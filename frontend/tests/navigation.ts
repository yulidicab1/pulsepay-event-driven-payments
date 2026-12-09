import { expect, type Page } from "@playwright/test";
export async function goTo(page: Page, section: "Overview" | "Payments" | "Webhooks" | "Reconciliation" | "Account") {
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
  const menu = page.getByRole("button", { name: "Open workspace navigation", exact: true });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("link", { name: section, exact: true }).click();
  await expect(page.getByRole("heading", { name: section, exact: true })).toBeVisible();
}
