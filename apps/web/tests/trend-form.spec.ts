import { expect, test, type Page } from "@playwright/test";

const info = {
  id: "precipitation", name: "Daily precipitation",
  definition: "Precipitation test fixture.", source: "Test fixture", units: "mm",
  provider: "earth_engine", product: "GPM_3IMERGM_07", configured: true,
  start_date: "2020-10-01", end_date: "2025-01-31", available_days: 1004,
  available_periods: [
    { start_date: "2020-10-01", end_date: "2023-05-31" },
    { start_date: "2025-01-01", end_date: "2025-01-31" },
  ],
  bbox: { west: -118.5, south: 14.5, east: -86.6, north: 32.8 },
  resolution_deg: 0.1, seasonality_available: true,
};
const catalog = {
  country: { code: "00", name: "México", level: "pais", area_km2: 1940118.4 },
  states: [
    { code: "01", name: "Aguascalientes", level: "estado", area_km2: 5630.5,
      municipalities: [{ code: "01001", name: "Aguascalientes", level: "municipio", area_km2: 1169.3 }] },
    { code: "09", name: "Ciudad de México", level: "estado", area_km2: 1495,
      municipalities: [{ code: "09002", name: "Azcapotzalco", level: "municipio", area_km2: 33.6 }] },
  ],
  source: "INEGI, Marco Geoestadístico",
  method: "fracción de celda × cos(lat); renormalizado por celdas con dato",
};
const response = {
  series: [
    { date: "2020-10-01", value: 1.2, raw_value: 1.2, trend_value: 1.3, valid_days: 31, expected_days: 31 },
    { date: "2021-05-01", value: null, raw_value: null, trend_value: null, valid_days: 0, expected_days: 31 },
    { date: "2025-01-01", value: 2.1, raw_value: 2.1, trend_value: 2, valid_days: 31, expected_days: 31 },
  ],
  trend: {
    ols: { slope_per_decade: 0.5, confidence_interval_95: [-0.2, 1.2], p_value: 0.2, r_squared: 0.3, significant: false },
    mann_kendall: { tau: 0.3, p_value: 0.3, sen_slope_per_decade: 0.4, significant: false },
    seasonal_mann_kendall: null,
  },
  significant: false,
  meta: {
    source: "Test fixture", units: "mm", frequency: "monthly", remove_seasonality: false,
    provider: "earth_engine", product: "GPM_3IMERGM_07", original_units: "mm/h",
    cached: false, coverage_basis: "Calendar days represented by complete months",
    start_date: "2020-10-01", end_date: "2025-01-31", n: 8, observed_days: 243,
    missing_days: 1341, coverage: 0.15, n_cells: 1,
    location: { type: "point", latitude: 19.45, longitude: -99.15 }, alpha: 0.05,
  },
  warnings: ["Insufficient observed annual cycles for climatic interpretation.", "Gaps are not filled or treated as zero."],
};

async function open(page: Page) {
  await page.goto("/app");
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeEnabled();
}

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/datasets/precipitation**", route => route.fulfill({ json: info }));
  await page.route("**/api/v1/regions**", route => route.fulfill({ json: catalog }));
});

test("sends point parameters and shows statistics, warnings and gaps", async ({ page }) => {
  await page.route("**/api/v1/trend", async route => {
    expect(route.request().postDataJSON()).toEqual({
      provider: "earth_engine",
      location: { type: "point", latitude: 19.4326, longitude: -99.1332 },
      start_date: info.start_date, end_date: info.end_date,
      frequency: "monthly", remove_seasonality: false,
    });
    await route.fulfill({ json: response });
  });
  await open(page);
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("0.500");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("Not statistically significant");
  await expect(page.getByRole("region", { name: "Data warnings" })).toContainText("Insufficient observed annual cycles");
  await expect(page.getByLabel("Precipitation time series")).toBeVisible();
  await page.getByText("Series values", { exact: true }).click();
  await expect(page.getByRole("table", { name: "Time series values" })).toContainText("No observations");
});

test("all Mexico selects INEGI country 00 instead of the grid rectangle", async ({ page }) => {
  await page.route("**/api/v1/trend", async route => {
    expect(route.request().postDataJSON().location).toEqual({ type: "region", code: "00" });
    await route.fulfill({ json: { ...response, meta: { ...response.meta, n_cells: null,
      location: { type: "region", ...catalog.country, method: catalog.method } } } });
  });
  await open(page);
  await page.getByRole("button", { name: "All Mexico" }).click();
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("México");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("1940118.4");
});

test("new coverage enables seasonality but a short subrange does not", async ({ page }) => {
  await open(page);
  await expect(page.getByLabel("Remove seasonal cycle")).toBeEnabled();
  await expect(page.getByLabel("Start Date", { exact: true })).toHaveAttribute("min", info.start_date);
  await expect(page.getByLabel("End Date", { exact: true })).toHaveAttribute("max", info.end_date);
  await page.getByLabel("Start Date", { exact: true }).fill("2025-01-01");
  await expect(page.getByLabel("Remove seasonal cycle")).toBeDisabled();
});

test("shows validation details from the API", async ({ page }) => {
  await page.route("**/api/v1/trend", route =>
    route.fulfill({ status: 422, json: { detail: "Rectangle contains no grid-cell centers." } }));
  await open(page);
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText("422");
  await expect(page.locator("form").getByRole("alert")).toContainText("no grid-cell centers");
});

test("shows a network error and permits retry", async ({ page }) => {
  await page.route("**/api/v1/trend", route => route.abort());
  await open(page);
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText("Could not reach the API");
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeEnabled();
});

test("prevents reversed dates locally", async ({ page }) => {
  await open(page);
  await page.getByLabel("Start Date", { exact: true }).fill("2025-01-30");
  await page.getByLabel("End Date", { exact: true }).fill("2020-10-02");
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText("Start date must not be after end date");
});

test("loading prevents duplicate requests and explains delays", async ({ page }) => {
  await page.clock.install();
  await page.route("**/api/v1/trend", () => {});
  await open(page);
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("button", { name: "Analyzing…" })).toBeDisabled();
  await page.clock.fastForward(5_100);
  await expect(page.getByRole("status")).toContainText("server may need a minute");
});

test("dataset failure has a retry action", async ({ page }) => {
  await page.route("**/api/v1/datasets/precipitation**", route =>
    route.fulfill({ status: 503, json: { detail: "No local precipitation files found." } }));
  await page.goto("/app");
  await expect(page.locator(".error").getByRole("alert")).toContainText("No local precipitation files");
  await expect(page.getByRole("button", { name: "Retry loading data" })).toBeVisible();
});

test("does not label an unavailable test as non-significant", async ({ page }) => {
  await page.route("**/api/v1/trend", route => route.fulfill({
    json: { ...response, trend: null, significant: null },
  }));
  await open(page);
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("Not calculated");
});

test("two complete non-leap years enable seasonal analysis, annual frequency does not", async ({ page }) => {
  const complete = {
    ...info, start_date: "2021-01-01", end_date: "2022-12-31", seasonality_available: true,
    available_periods: [{ start_date: "2021-01-01", end_date: "2022-12-31" }],
  };
  await page.route("**/api/v1/datasets/precipitation**", route => route.fulfill({ json: complete }));
  await open(page);
  await expect(page.getByLabel("Remove seasonal cycle")).toBeEnabled();
  await page.getByLabel("Remove seasonal cycle").check();
  await page.getByLabel("Frequency", { exact: true }).selectOption("annual");
  await expect(page.getByLabel("Remove seasonal cycle")).toBeDisabled();
  await expect(page.getByLabel("Remove seasonal cycle")).not.toBeChecked();
});

test("seasonal controls count selected observed cycles, not the elapsed date span", async ({ page }) => {
  const mixed = {
    ...info, start_date: "2020-01-01", end_date: "2025-12-31", seasonality_available: true,
    available_periods: [
      { start_date: "2020-01-01", end_date: "2021-12-31" },
      { start_date: "2025-01-01", end_date: "2025-01-31" },
    ],
  };
  await page.route("**/api/v1/datasets/precipitation**", route => route.fulfill({ json: mixed }));
  await open(page);
  await page.getByLabel("Start Date", { exact: true }).fill("2021-01-01");
  await expect(page.getByLabel("Remove seasonal cycle")).toBeDisabled();
});

test("state and municipality menus submit regional codes and reset on state change", async ({ page }) => {
  const submitted: string[] = [];
  await page.route("**/api/v1/trend", async route => {
    const location = route.request().postDataJSON().location;
    expect(location.type).toBe("region");
    submitted.push(location.code);
    await route.fulfill({ json: response });
  });
  await open(page);
  await page.getByLabel("Selection", { exact: true }).selectOption("region");
  await page.getByLabel("State", { exact: true }).selectOption("09");
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect.poll(() => submitted.length).toBe(1);
  expect(submitted[0]).toBe("09");
  await page.getByLabel("Municipality", { exact: true }).selectOption("09002");
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect.poll(() => submitted.length).toBe(2);
  expect(submitted[1]).toBe("09002");
  await page.getByLabel("State", { exact: true }).selectOption("01");
  await expect(page.getByLabel("Municipality", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Municipality", { exact: true })).not.toContainText("Azcapotzalco");
});

test("a regional catalog failure leaves point analysis available", async ({ page }) => {
  await page.route("**/api/v1/regions**", route =>
    route.fulfill({ status: 503, json: { detail: "Regional and grid time axes differ." } }));
  await page.route("**/api/v1/trend", route => route.fulfill({ json: response }));
  await open(page);
  await expect(page.getByRole("button", { name: "All Mexico" })).toBeDisabled();
  await expect(page.getByText(/Regional and grid time axes differ/)).toBeVisible();
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("region", { name: "Analysis results" })).toBeVisible();
});

test("unconfigured Earth Engine offers an explicit local backup without claiming automatic fallback", async ({ page }) => {
  await page.route("**/api/v1/datasets/precipitation**", route => {
    const local = new URL(route.request().url()).searchParams.get("provider") === "local";
    return route.fulfill({ json: { ...info, provider: local ? "local" : "earth_engine",
      product: local ? "GPM_3IMERGDF_07" : "GPM_3IMERGM_07", configured: local } });
  });
  await page.route("**/api/v1/trend", async route => {
    expect(route.request().postDataJSON().provider).toBe("local");
    await route.fulfill({ json: { ...response, meta: { ...response.meta, provider: "local", product: "GPM_3IMERGDF_07", original_units: "mm/day" } } });
  });
  await page.goto("/app");
  await expect(page.getByText(/Earth Engine credentials are not configured/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeDisabled();
  await page.getByLabel("Data source", { exact: true }).selectOption("local");
  await expect(page.getByRole("button", { name: "Analyze precipitation" })).toBeEnabled();
  await page.getByRole("button", { name: "Analyze precipitation" }).click();
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("GPM_3IMERGDF_07");
  await expect(page.getByRole("region", { name: "Analysis results" })).toContainText("accumulations in mm");
});
