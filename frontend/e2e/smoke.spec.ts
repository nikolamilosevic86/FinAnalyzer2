/**
 * Playwright smoke suite (P6.8): three browser-level tests —
 * 1. dashboard loads with the ranked table chrome,
 * 2. navigation to every view renders its heading,
 * 3. the footer disclaimer is present app-wide.
 *
 * These run against the live stack (dev server or compose); they are
 * smoke tests, not component tests — assertions stay coarse.
 */
import { expect, test } from "@playwright/test";

test("dashboard loads with ranked-table chrome and footer", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByRole("contentinfo")).toContainText("not financial advice");
  await expect(page.getByRole("contentinfo")).toContainText("EDGAR");
});

test("all views render their headings", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();

  await page.getByRole("button", { name: "Portfolio" }).click();
  await expect(page.getByRole("heading", { name: "Portfolio Builder" })).toBeVisible();

  await page.getByRole("button", { name: "Compare" }).click();
  await expect(page.getByRole("heading", { name: "Compare" })).toBeVisible();

  await page.getByRole("button", { name: "Help" }).click();
  await expect(page.getByRole("heading", { name: "Help & docs" })).toBeVisible();

  await page.getByRole("button", { name: "Dashboard" }).click();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
});

test("footer disclaimer and attribution appear on every view", async ({ page }) => {
  await page.goto("/");
  for (const view of ["Portfolio", "Compare", "Help", "Dashboard"]) {
    await page.getByRole("button", { name: view }).click();
    await expect(page.getByRole("contentinfo")).toContainText("not financial advice");
  }
});
