import assert from "node:assert/strict";
import test from "node:test";
import { copyPanel, defaultTools, frequenciesFor } from "../src/lib/comparison.ts";
import {
  UI_MEASURES, applyPreset, defaultMeasure, deltaVsA, describeAdjustment, fillLabel, insightRequest, measureKey, measureRequest, orderMonths,
  presetLabel, seasonHalf, setVariable, toggleMonth, valueAt,
} from "../src/lib/measures.ts";
import { colorFor, RAMP, scaleMaximum, valueAtCoordinate } from "../src/lib/raster.ts";
import type { MeasureInfo, MeasureResult, PrecipitationMap } from "../src/lib/trend-types";

const info = { id: "trend", scale: "monthly", available: true, available_years: [1998, 2025] } as MeasureInfo;
const place = { type: "region", code: "09" } as const;

test("daily and weekly views are offered only for the local daily product", () => {
  assert.deepEqual(frequenciesFor("local"), ["daily", "weekly", "monthly", "annual"]);
  assert.deepEqual(frequenciesFor("local_monthly"), ["monthly", "annual"]);
  assert.deepEqual(frequenciesFor("earth_engine"), ["monthly", "annual"]);
});

test("official season presets send the season and default years follow the measure scale", () => {
  const request = measureRequest(defaultMeasure(), place, info);
  assert.equal(request?.season, "rainy");
  assert.deepEqual(request?.months, [5, 6, 7, 8, 9, 10, 11]);
  assert.deepEqual(request?.period, [1998, 2025]);
  const dry = applyPreset(defaultMeasure(), "dry");
  assert.equal(dry.season, "dry");
  const custom = applyPreset(defaultMeasure(), "6,7,8,9");
  assert.equal(custom.season, null);
  assert.deepEqual(measureRequest({ ...custom, yearStart: 2010, yearEnd: 2000 }, place, info)?.period, [2000, 2010]);
});

test("seasons follow the measure scale: exact cut for daily, whole months for monthly", () => {
  const daily = { ...info, id: "wet_days", scale: "daily", available_years: [2014, 2025] } as MeasureInfo;
  const dry = applyPreset(defaultMeasure(), "dry");
  assert.deepEqual(measureRequest(dry, place, info)?.months, [12, 1, 2, 3, 4]);
  assert.deepEqual(measureRequest(dry, place, daily)?.months, [11, 12, 1, 2, 3, 4, 5]);
  assert.equal(presetLabel("dry", "", "monthly"), "Dry season (Dec–Apr)");
  assert.equal(presetLabel("rainy", "", "daily"), "Rainy season (15 May–15 Nov)");
  assert.equal(presetLabel("custom", "Custom months", "monthly"), "Custom months");
  assert.deepEqual(seasonHalf("rainy", "monthly"), {});
  assert.deepEqual(seasonHalf("rainy", "daily"), { 5: "start", 11: "end" });
  assert.deepEqual(toggleMonth(dry, 4, "monthly").months, [12, 1, 2, 3]);
});

test("editing a month leaves the official season and keeps wrapping seasons ordered", () => {
  assert.deepEqual(orderMonths([1, 2, 11, 12]), [11, 12, 1, 2]);
  assert.deepEqual(orderMonths([3, 1, 2]), [1, 2, 3]);
  const edited = toggleMonth(defaultMeasure(), 11);
  assert.equal(edited.season, null);
  assert.equal(edited.preset, "custom");
  assert.deepEqual(edited.months, [5, 6, 7, 8, 9, 10]);
  const core = toggleMonth({ ...applyPreset(defaultMeasure(), "6,7,8,9") }, 10);
  assert.deepEqual(toggleMonth(core, 10).months, [6, 7, 8, 9]);
  assert.equal(toggleMonth(core, 10).preset, "6,7,8,9");
  const single = applyPreset(defaultMeasure(), "custom");
  assert.deepEqual(toggleMonth({ ...single, months: [3] }, 3).months, [3]); // never empty
});

test("A | B measure differences use percentage points for percentages and relative % for amounts", () => {
  assert.deepEqual(deltaVsA(30, 20, "%"), { value: 10, kind: "pp" });
  assert.deepEqual(deltaVsA(30, 20, "%/decade"), { value: 10, kind: "pp" });
  assert.deepEqual(deltaVsA(30, 20, "mm"), { value: 50, kind: "%" });
  assert.equal(deltaVsA(30, 0, "mm"), null);
  assert.equal(deltaVsA(30, null, "mm"), null);
  assert.equal(deltaVsA(0.01, 0.2, ""), null);
});

test("measure results follow the place and settings that produced them", () => {
  const config = defaultMeasure();
  assert.equal(measureKey(config, place), measureKey(structuredClone(config), { ...place }));
  assert.notEqual(measureKey(config, place), measureKey(config, { type: "region", code: "14" }));
  assert.notEqual(measureKey(config, place), measureKey({ ...config, days: 10 }, place));
  const result = { median: { rx1day_mm: 40 }, threshold_mm: 10 } as unknown as MeasureResult;
  assert.equal(valueAt(result, "median.rx1day_mm"), 40);
  assert.equal(valueAt(result, "median.missing"), undefined);
  assert.equal(fillLabel("Day ≥ {threshold_mm} mm", result), "Day ≥ 10 mm");
});

test("copying a panel's tools gives independent measure and map settings", () => {
  const tools = defaultTools();
  const copy = structuredClone(tools);
  copy.measure.months.push(12);
  copy.raster.start = "2024-01-01";
  assert.deepEqual(tools.measure.months, [5, 6, 7, 8, 9, 10, 11]);
  assert.equal(tools.raster.start, "");
  assert.notEqual(copyPanel, undefined);
});

test("raster colors, shared scale and cell lookup", () => {
  assert.deepEqual(colorFor(0), [0xcd, 0xe2, 0xfb]);
  assert.deepEqual(colorFor(2), colorFor(1));
  assert.equal(RAMP.length, 13);
  const map = { lat: [20, 20.1], lon: [-100, -99.9], z: [[1, 2], [3, null]], p98_mm: 80 } as unknown as PrecipitationMap;
  assert.equal(scaleMaximum([map, { ...map, p98_mm: 120 }]), 120);
  assert.equal(scaleMaximum([null]), 1);
  assert.equal(valueAtCoordinate(map, 20.09, -99.91), null);
  assert.equal(valueAtCoordinate(map, 20.01, -99.92), 2);
  assert.equal(valueAtCoordinate(map, 25, -99.9), null);
});


test("switching variable picks that variable's default measure and keeps months", () => {
  const config = applyPreset(defaultMeasure(), "6,7,8,9");
  const temperature = setVariable({ ...config, yearStart: 2000 }, "temperature");
  assert.equal(temperature.measure, "t_trend");
  assert.deepEqual(temperature.months, [6, 7, 8, 9]);
  assert.equal(temperature.yearStart, null);
  assert.equal(setVariable(temperature, "temperature"), temperature);
  assert.ok(UI_MEASURES.temperature.every(id => !UI_MEASURES.precipitation.includes(id)));
});

test("temperature requests carry percentile, fixed threshold and run length; rain requests do not", () => {
  const tempInfo = { ...info, id: "hot_days", scale: "daily", variable: "temperature", available_years: [2014, 2025] } as MeasureInfo;
  const config = { ...setVariable(defaultMeasure(), "temperature"), measure: "hot_days", tempThreshold: 35 };
  const request = measureRequest(config, place, tempInfo);
  assert.equal(request?.temp_threshold, 35);
  assert.equal(request?.percentile, 90);
  assert.equal(request?.min_run, 3);
  assert.equal(measureRequest(defaultMeasure(), place, info)?.percentile, undefined);
});

test("insights pair a temperature panel with a precipitation panel in either order", () => {
  const rain = defaultMeasure();
  const heat = { ...setVariable(defaultMeasure(), "temperature"), yearStart: 2005, yearEnd: null };
  const other = { type: "region", code: "19" } as const;
  assert.equal(insightRequest(rain, place, rain, other), null);       // same variable: compare measures instead
  assert.equal(insightRequest(rain, null, heat, other), null);        // a place is missing
  const request = insightRequest(heat, place, rain, other);
  assert.equal(request?.a.variable, "temperature");
  assert.equal(request?.b.variable, "precipitation");
  assert.deepEqual(request?.a.period, [2005, 2100]);                  // open end: the API clips to the data
  assert.equal(request?.b.period, null);
  assert.deepEqual(request?.a.months, [5, 6, 7, 8, 9, 10, 11]);
  assert.equal(request?.a.season, "rainy");
  assert.deepEqual(insightRequest(rain, other, heat, place)?.b.place, place);
});

test("temperature differences between A and B are in degrees, never percent", () => {
  assert.deepEqual(deltaVsA(21.5, 20.9, "°C"), { value: 21.5 - 20.9, kind: "°C" });
  assert.deepEqual(deltaVsA(0.5, 0.3, "°C/decade"), { value: 0.5 - 0.3, kind: "°C/decade" });
});

test("insights align to panel A by default and say what was adjusted", () => {
  const rain = defaultMeasure();
  const heat = setVariable(defaultMeasure(), "temperature");
  assert.equal(insightRequest(rain, place, heat, place)?.align, "a");
  assert.equal(insightRequest(rain, place, heat, place, "own")?.align, "own");
  assert.equal(describeAdjustment({ field: "place", from: "Sonora (26)", to: "Nuevo León (19)" }), "place Sonora (26) → Nuevo León (19)");
  assert.equal(describeAdjustment({ field: "months", from: [6, 7, 8], to: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] }),
    "months Jun, Jul, Aug → full year");
  assert.equal(describeAdjustment({ field: "years", from: null, to: [2000, 2020] }), "years all years → 2000–2020");
});
