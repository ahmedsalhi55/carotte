import { expect, test } from "@playwright/test";

import { DOLLAR_UID, HOLE_UID, mockApi, posted } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await mockApi(page);
});

test("map page lists extracted holes and the attribution", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Val-d'Or – Bourlamaque")).toBeVisible();
  await expect(page.getByRole("button", { name: /L-81-4A/ })).toBeVisible();
  await expect(page.getByText(/Contains data from SIGÉOM/)).toBeVisible();
  await expect(page.getByText(/not affiliated with any mining company/)).toBeVisible();
});

test("hole view shows checks, collar and lithology with its evidence", async ({ page }) => {
  await page.goto(`/holes/${HOLE_UID}`);
  await expect(page.getByRole("heading", { name: "L-81-4A" })).toBeVisible();
  await expect(page.getByText("0.07 %")).toBeVisible();
  await expect(page.getByRole("cell", { name: "BW CASING (removed)" })).toBeVisible();
  // clicking a row shows its printed text in the evidence panel
  await page.getByRole("cell", { name: /massive, f\. to m\. gr\./ }).click();
  await expect(page.getByText("71'-345.5' GRANODIORITE", { exact: true })).toBeVisible();
});

test("ask page answers with a citation", async ({ page }) => {
  await page.goto("/ask");
  await page.getByRole("button", { name: /What was the ultimate depth of hole AN-1/ }).click();
  await expect(page.getByText("The ultimate depth of hole AN-1 was 415'.")).toBeVisible();
  await expect(page.getByRole("button", { name: "GM 37630 · p. 2" })).toBeVisible();
});

test("French interface translates navigation, headers and page text", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("carotte.lang", "fr"));
  await page.goto(`/holes/${HOLE_UID}`);
  await expect(page.getByRole("heading", { name: "L-81-4A" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Lithologie/ })).toBeVisible();
  await expect(page.getByText("Pendage").first()).toBeVisible();
  await page.goto("/export");
  await expect(page.getByText("Lignes à inclure")).toBeVisible();
  await expect(page.getByRole("button", { name: "Télécharger le .zip" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "fr");
});

test("dollar-value assays ask for the report's gold price and send it", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("carotte.reviewer", "tester"));
  await page.goto(`/holes/${DOLLAR_UID}`);
  await expect(page.getByText(/Gold is given as a dollar value per ton \(1 of this hole's assays\)/)).toBeVisible();
  await page.getByRole("button", { name: "Enter gold price" }).click();
  await page.getByLabel("Gold price, $ per troy ounce").fill("35.00");
  await page.getByPlaceholder(/Where it is printed/).fill("p. 2: gold at $35.00");
  await page.getByRole("button", { name: "Save" }).click();
  await expect.poll(() => posted.find((x) => x.path === "/api/review/gold-price")?.body).toMatchObject({
    doc_id: "GM 37630", price_per_oz: 35, evidence: "p. 2: gold at $35.00", reviewer: "tester",
  });
});
