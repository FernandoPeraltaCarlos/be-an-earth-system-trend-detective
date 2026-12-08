import { expect, test } from "@playwright/test";

test("browser analyzes the bundled real IMERG data", async ({ page }) => {
  test.skip(process.env.E2E_REAL_API !== "1", "Start Docker and use npm run test:integration.");
  await page.goto("/app");
  await page.getByLabel("Data source", { exact: true }).selectOption("local");
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeEnabled();
  await expect(page.getByLabel("Remove seasonal cycle")).toBeEnabled();
  await page.getByRole("button", { name: "All Mexico" }).click();
  await page.getByLabel("Remove seasonal cycle").check();
  const request = page.waitForResponse("http://localhost:8000/api/v1/trend");
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  expect((await request).status()).toBe(200);
  await expect(page.getByRole("region", { name: "Analysis results" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("México");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("Seasonal Mann-Kendall");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("1004 represented days");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("GPM_3IMERGDF_07");
  await expect(page.getByLabel("Precipitation time series")).toBeVisible();
});

test("browser analyzes real Earth Engine data", async ({ page }) => {
  test.skip(process.env.E2E_REAL_EE !== "1", "Requires Earth Engine credentials; use E2E_REAL_EE=1.");
  await page.goto("/app");
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeEnabled();
  await page.getByLabel("Start Date", { exact: true }).fill("2001-01-01");
  await page.getByLabel("End Date", { exact: true }).fill("2024-12-31");
  await page.getByLabel("Frequency", { exact: true }).selectOption("annual");
  const request = page.waitForResponse("http://localhost:8000/api/v1/trend");
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  expect((await request).status()).toBe(200);
  const results = page.getByRole("region", { name: "Analysis results" });
  await expect(results).toContainText("Provider: earth_engine");
  await expect(results).toContainText("GPM_3IMERGM_07");
  await expect(results).toContainText("Annual accumulations in mm");
  await expect(page.getByLabel("Precipitation time series")).toBeVisible();
});
