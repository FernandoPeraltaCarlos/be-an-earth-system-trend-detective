import assert from "node:assert/strict";
import test from "node:test";
import { copyPanel, defaultPanel, followPlace, frequenciesFor, jointConfig, jointWindow, sharedFrequencies, percentChange, percentComparable, sharedDomain, sharedRange, resultForConfig } from "../src/lib/comparison.ts";
import { HEAT_RAMP, RAMP, rasterScale } from "../src/lib/raster.ts";
import type { DatasetInfo, PrecipitationMap, TemperatureMap } from "../src/lib/trend-types";
import type { TrendResponse } from "../src/lib/trend-types";
import { drawnSelection, sameView, canMapSelection, mapLayerPolicy } from "../src/lib/map-selection.ts";

function result(value: number, overrides = {}): TrendResponse {
  return {
    series: [{ date: "2021-01-01", value, trend_value: value + 1 }],
    meta: { provider: "local", product: "GPM_3IMERGDF_07", frequency: "monthly", units: "mm",
      start_date: "2021-01-01", end_date: "2021-12-31", remove_seasonality: false, coverage: 1,
      ...overrides },
    descriptive: { complete_periods: 12 },
  } as unknown as TrendResponse;
}

test("copy A to B creates independent nested configuration and keeps local default", () => {
  const a = defaultPanel();
  assert.equal(a.provider, "local");
  const b = copyPanel(a);
  assert.notEqual(a, b);
  assert.notEqual(a.location, b.location);
  b.start = "2020-01-01";
  assert.equal(a.start, "");
});

test("copied polygon vertices and holes do not share mutable arrays", () => {
  const a = defaultPanel();
  a.mode = "polygon";
  a.location = { type: "polygon", geometry: { type: "Polygon", coordinates: [
    [[-100, 20], [-99, 20], [-99, 21], [-100, 20]],
    [[-99.8, 20.1], [-99.6, 20.1], [-99.6, 20.2], [-99.8, 20.1]],
  ] } };
  const b = copyPanel(a);
  assert.equal(b.location?.type, "polygon");
  if (b.location?.type !== "polygon") throw new Error("Polygon expected");
  b.location.geometry.coordinates[0][0][0] = -101;
  assert.equal(a.location.geometry.coordinates[0][0][0], -100);
});

test("percent deltas do not divide by zero or invent missing values", () => {
  assert.equal(percentChange(100, 125), 25);
  assert.equal(percentChange(100, 80), -20);
  assert.equal(percentChange(0, 1), null);
  assert.equal(percentChange(null, 1), null);
});

test("unlike products, dates or frequencies are not comparable percent totals", () => {
  assert.equal(percentComparable(result(1), result(2)), true);
  assert.equal(percentComparable(result(1), result(2, { provider: "earth_engine" })), false);
  assert.equal(percentComparable(result(1), result(2, { start_date: "2022-01-01" })), false);
  assert.equal(percentComparable(result(1), result(2, { frequency: "annual" })), false);
});

test("shared scale contains both series and fit, but not unlike anomaly modes", () => {
  const domain = sharedDomain(result(10), result(200))!;
  assert.ok(domain[0] <= 0 && domain[1] >= 201);
  assert.equal(sharedDomain(result(10), result(20, { remove_seasonality: true })), undefined);
});

test("map views tolerate tiny coordinate changes without synchronization loops", () => {
  assert.equal(sameView({ latitude: 20, longitude: -100, zoom: 6 },
    { latitude: 20.00000001, longitude: -100, zoom: 6 }), true);
  assert.equal(sameView({ latitude: 20, longitude: -100, zoom: 6 },
    { latitude: 20, longitude: -100, zoom: 7 }), false);
});

test("drawn rectangles become bounds and polygons retain their geometry", () => {
  const geometry: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[-100, 20], [-99, 20], [-99, 21], [-100, 20]]] };
  assert.deepEqual(drawnSelection(geometry, true), { type: "bbox", west: -100, east: -99, south: 20, north: 21 });
  assert.deepEqual(drawnSelection(geometry, false), { type: "polygon", geometry, name: "Drawn polygon" });
  assert.equal(drawnSelection({ type: "Point", coordinates: [-100, 20] }, false), null);
});

test("percentage comparisons require identical completeness and preliminary composition", () => {
  assert.equal(percentComparable(result(1), result(2, { coverage: 0.9 })), false);
  assert.equal(percentComparable(result(1), result(2, { product: "another" })), false);
  const b = result(2);
  b.series[0].late_days = 10;
  assert.equal(percentComparable(result(1), b), false);
});

test("empty numeric fields and inverted rectangles are not passed to Leaflet", () => {
  assert.equal(canMapSelection({ type: "point", latitude: NaN, longitude: -100 }), false);
  assert.equal(canMapSelection({ type: "point", latitude: 91, longitude: -100 }), false);
  assert.equal(canMapSelection({ type: "bbox", west: -99, east: -100, south: 20, north: 21 }), false);
  assert.equal(canMapSelection({ type: "point", latitude: 20, longitude: -100 }), true);
  assert.equal(canMapSelection(null), false);
});

test("late results are never shown under a new configuration, even before effects", () => {
  const submitted = defaultPanel();
  const response = result(100);
  const analysis = { config: submitted, result: response };
  assert.equal(resultForConfig(analysis, submitted), response);
  const changed = { ...submitted, start: "2022-01-01" };
  assert.equal(resultForConfig(analysis, changed), null);
  assert.equal(resultForConfig(analysis, copyPanel(submitted)), null);
  assert.equal(resultForConfig(null, submitted), null);
});

test("boundary panes stay below municipalities and editable selections regardless of fetch order", () => {
  const policy = mapLayerPolicy("region");
  assert.ok(policy.states < policy.municipalities);
  assert.ok(policy.municipalities < policy.selection);
  assert.equal(policy.boundariesInteractive, true);
  for (const mode of ["point", "bbox", "polygon"] as const) {
    assert.equal(mapLayerPolicy(mode).boundariesInteractive, false);
  }
});

test("joint mode: B shows A's place but keeps its own source, dates and analysis settings", () => {
  const a = { ...defaultPanel(), mode: "polygon" as const, municipalityLayer: "19",
    location: { type: "polygon" as const, geometry: { type: "Polygon" as const, coordinates: [[[-100, 25], [-99, 25], [-99, 26], [-100, 25]]] } } };
  const b = { ...defaultPanel(), provider: "local_monthly" as const, start: "2000-01-01" };
  const shown = followPlace(b, a);
  assert.equal(shown.mode, "polygon");
  assert.equal(shown.location, a.location);
  assert.equal(shown.municipalityLayer, "19");
  assert.equal(shown.provider, "local_monthly");
  assert.equal(shown.start, "2000-01-01");
  assert.equal(b.mode, "point");   // B's own place is untouched for independent mode
});

test("map colors: rain from 0 to p98, temperature p2–p98, shared only between the same variable", () => {
  const rain = (p98: number) => ({ lat: [], lon: [], z: [], p98_mm: p98 }) as unknown as PrecipitationMap;
  const heat = (p2: number, p98: number) => ({ lat: [], lon: [], z: [], p2, p98, stat: "mean" }) as unknown as TemperatureMap;
  assert.deepEqual(rasterScale(rain(80), null), { min: 0, max: 80, ramp: RAMP, unit: "mm", opacity: 0.78, smooth: false });
  assert.deepEqual(rasterScale(heat(12, 31), null), { min: 12, max: 31, ramp: HEAT_RAMP, unit: "°C", opacity: 0.55, smooth: true });
  assert.deepEqual(sharedRange(heat(12, 31), heat(8, 35)), { min: 8, max: 35 });
  assert.deepEqual(sharedRange(rain(80), rain(120)), { min: null, max: 120 });
  assert.equal(sharedRange(rain(80), heat(8, 35)), null);   // never one scale for mm and °C
  assert.equal(sharedRange(rain(80), null), null);
});

test("joint window: explicit dates, else the span both datasets cover; frequencies both can show", () => {
  const rain = { start_date: "2014-06-01", end_date: "2026-11-13", final_end: "2025-09-30" } as DatasetInfo;
  const heat = { start_date: "1998-01-01", end_date: "2025-09-30", final_end: "2025-09-30" } as DatasetInfo;
  assert.deepEqual(jointWindow(defaultPanel(), rain, heat), { start: "2014-06-01", end: "2025-09-30" });
  assert.deepEqual(jointWindow({ ...defaultPanel(), start: "2020-01-01", end: "2020-12-31" }, rain, heat),
    { start: "2020-01-01", end: "2020-12-31" });
  assert.deepEqual(jointWindow({ ...defaultPanel(), start: "2005-01-01", end: "2026-06-30" }, rain, heat),
    { start: "2014-06-01", end: "2025-09-30" });   // typed dates outside the shared span are clamped
  assert.deepEqual(frequenciesFor("local_temperature_daily"), ["daily", "weekly", "monthly", "annual"]);
  assert.deepEqual(sharedFrequencies("local", "local_temperature"), ["monthly", "annual"]);
  const a = { ...defaultPanel(), frequency: "weekly" as const, seasonal: true };
  const b = { ...defaultPanel(), provider: "local_temperature" as const };
  const shown = jointConfig(b, a, { start: "2015-01-01", end: "2024-12-31" }, sharedFrequencies("local", "local_temperature"));
  assert.equal(shown.frequency, "monthly");        // weekly is not available to monthly temperature
  assert.equal(shown.provider, "local_temperature");
  assert.deepEqual([shown.start, shown.end], ["2015-01-01", "2024-12-31"]);
});
