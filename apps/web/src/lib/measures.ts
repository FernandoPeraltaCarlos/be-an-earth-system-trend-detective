import type {
  InsightAdjustment, InsightAlign, InsightRequest, InsightSide, Location, MeasureInfo, MeasureRequest, MeasureResult, MeasureScale, Season, Variable,
} from "./trend-types";

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * Seasons by measure scale. Daily: exact official cut (`half` marks months covered only partly).
 * Monthly: whole months (rainy May–Nov, dry Dec–Apr), the accepted trade-off of the long monthly record.
 */
export const SEASON_PRESETS: Record<Season, {
  label: Record<MeasureScale, string>; months: number[]; monthly: number[]; half: Record<number, "start" | "end">;
}> = {
  rainy: { label: { daily: "Rainy season (15 May–15 Nov)", monthly: "Rainy season (May–Nov)" },
    months: [5, 6, 7, 8, 9, 10, 11], monthly: [5, 6, 7, 8, 9, 10, 11], half: { 5: "start", 11: "end" } },
  dry: { label: { daily: "Dry season (16 Nov–14 May)", monthly: "Dry season (Dec–Apr)" },
    months: [11, 12, 1, 2, 3, 4, 5], monthly: [12, 1, 2, 3, 4], half: { 11: "start", 5: "end" } },
};

/** Months a season really covers at this scale, and which of them only partly (daily only). */
export function seasonMonths(season: Season, scale: MeasureScale): number[] {
  return scale === "monthly" ? SEASON_PRESETS[season].monthly : SEASON_PRESETS[season].months;
}
export function seasonHalf(season: Season | null, scale: MeasureScale): Record<number, "start" | "end"> {
  return season && scale === "daily" ? SEASON_PRESETS[season].half : {};
}
/** Preset label named after the window the measure's scale actually uses. */
export function presetLabel(value: string, label: string, scale: MeasureScale): string {
  return value === "rainy" || value === "dry" ? SEASON_PRESETS[value].label[scale] : label;
}

export const MONTH_PRESETS: { value: string; label: string }[] = [
  { value: "rainy", label: SEASON_PRESETS.rainy.label.daily },
  { value: "dry", label: SEASON_PRESETS.dry.label.daily },
  { value: "6,7,8,9", label: "Rainy core Jun–Sep (literature comparison)" },
  { value: "1,2,3,4,5,6,7,8,9,10,11,12", label: "Full year" },
  { value: "custom", label: "Custom months" },
];
/** Measures that always use the whole monthly series. */
export const NO_MONTHS = ["drought", "mom"];
/** Measures offered in each panel by variable (comparisons of two places are what A | B is for).
 * Combined temperature × rain measures are not listed: they appear as A | B insights. */
export const UI_MEASURES: Record<Variable, string[]> = {
  precipitation: ["wet_days", "dry_spell", "intensity", "total", "pct_normal", "drought", "yoy", "mom", "trend"],
  temperature: ["hot_days", "warm_nights", "heat_waves", "temp_extremes", "t_mean", "t_anomaly", "heat_months", "t_trend"],
};
export const DEFAULT_MEASURE: Record<Variable, string> = { precipitation: "trend", temperature: "t_trend" };
export const VARIABLE_LABELS: Record<Variable, string> = { precipitation: "Precipitation", temperature: "Temperature" };
/** Daily temperature measures that take a percentile or a fixed °C threshold. */
export const THRESHOLD_MEASURES = ["hot_days", "warm_nights", "heat_waves"];

export const variableOf = (info: MeasureInfo | undefined): Variable | "combined" => info?.variable ?? "precipitation";

export type MeasureConfig = {
  variable: Variable;
  measure: string;
  preset: string;
  season: Season | null;
  months: number[];
  yearStart: number | null;
  yearEnd: number | null;
  threshold: number;
  days: number;
  scale: number;
  percentile: number;
  tempThreshold: number | null;   // fixed °C instead of the percentile
  minRun: number;
};

export function defaultMeasure(): MeasureConfig {
  return { variable: "precipitation", measure: "trend", preset: "rainy", season: "rainy",
    months: [...SEASON_PRESETS.rainy.months], yearStart: null, yearEnd: null, threshold: 1, days: 7, scale: 3,
    percentile: 90, tempThreshold: null, minRun: 3 };
}

/** Switching variable picks that variable's default measure; months and years are kept. */
export function setVariable(config: MeasureConfig, variable: Variable): MeasureConfig {
  if (variable === config.variable) return config;
  return { ...config, variable, measure: DEFAULT_MEASURE[variable], yearStart: null, yearEnd: null };
}

/** Orders months so seasons crossing the year (Nov–Apr) start after the largest gap. */
export function orderMonths(months: number[]): number[] {
  const sorted = [...new Set(months)].sort((a, b) => a - b);
  if (sorted.length === 12 || sorted.length < 2) return sorted;
  let gap = -1;
  let start = 0;
  sorted.forEach((month, index) => {
    const next = index + 1 === sorted.length ? sorted[0] + 12 : sorted[index + 1];
    if (next - month > gap) { gap = next - month; start = (index + 1) % sorted.length; }
  });
  return [...sorted.slice(start), ...sorted.slice(0, start)];
}

export function applyPreset(config: MeasureConfig, preset: string): MeasureConfig {
  if (preset === "custom") return { ...config, preset, season: null };
  if (preset === "rainy" || preset === "dry") {
    return { ...config, preset, season: preset, months: [...SEASON_PRESETS[preset].months] };
  }
  return { ...config, preset, season: null, months: preset.split(",").map(Number) };
}

export function toggleMonth(config: MeasureConfig, month: number, scale: MeasureScale = "daily"): MeasureConfig {
  // Editing a month leaves the official season, starting from the months it covers at this scale.
  const base = config.season ? seasonMonths(config.season, scale) : config.months;
  const set = new Set(base);
  if (set.has(month)) set.delete(month); else set.add(month);
  if (!set.size) return config;
  const months = orderMonths([...set]);
  const preset = MONTH_PRESETS.find(item => item.value === months.join(","))?.value ?? "custom";
  return { ...config, preset, season: null, months };
}

export function measureYears(config: MeasureConfig, info: MeasureInfo | undefined): [number, number] | null {
  const available = info?.available_years;
  if (!available) return null;
  const start = config.yearStart ?? available[0];
  const end = config.yearEnd ?? available[1];
  return [Math.min(start, end), Math.max(start, end)];
}

export function measureRequest(config: MeasureConfig, place: Location, info: MeasureInfo | undefined): MeasureRequest | null {
  const period = measureYears(config, info);
  if (!period) return null;
  // With a season the API cuts days exactly (daily) or uses whole months (monthly).
  const months = config.season ? seasonMonths(config.season, info?.scale ?? "daily") : config.months;
  const body: MeasureRequest = { measure: config.measure, place, months, season: config.season, period,
    threshold: config.threshold, days: config.days, scale: config.scale };
  if (variableOf(info) === "temperature") {
    Object.assign(body, { percentile: config.percentile, temp_threshold: config.tempThreshold, min_run: config.minRun });
  }
  return body;
}

/** A panel as the insights see it. Seasons are sent as such: the API cuts days or whole months per measure. */
export function insightSide(config: MeasureConfig, place: Location): InsightSide {
  const period: [number, number] | null = config.yearStart !== null || config.yearEnd !== null
    ? [Math.min(config.yearStart ?? 1990, config.yearEnd ?? 2100), Math.max(config.yearStart ?? 1990, config.yearEnd ?? 2100)]
    : null;
  return { variable: config.variable, place, months: config.season ? [...SEASON_PRESETS[config.season].months] : config.months,
    season: config.season, period };
}

/** Insights apply only to a temperature panel paired with a precipitation panel, in either order. */
export function insightRequest(a: MeasureConfig, placeA: Location | null, b: MeasureConfig,
  placeB: Location | null, align: InsightAlign = "a"): InsightRequest | null {
  if (!placeA || !placeB || a.variable === b.variable) return null;
  const temperature = a.variable === "temperature" ? a : b;
  return { a: insightSide(a, placeA), b: insightSide(b, placeB), percentile: temperature.percentile,
    days: (a.variable === "precipitation" ? a : b).days, scale: (a.variable === "precipitation" ? a : b).scale, align };
}

/** Identity of a measure request: results are shown only while place and settings are unchanged. */
export function measureKey(config: MeasureConfig, place: Location | null): string {
  return JSON.stringify({ config, place });
}

/** Main figures per measure: [path, label (may use {field}), unit, CI path]. */
export const MAIN_FIGURES: Record<string, [string, string, string, string?][]> = {
  wet_days: [["probability_pct", "Probability of a day ≥ {threshold_mm} mm", "%", "ci95_pct"],
    ["expected_days_per_month", "Wet days per month", "days"]],
  dry_spell: [["dry_window_probability_pct", "Probability of {days} dry days in a row", "%"],
    ["median_longest_spell", "Longest dry spell (annual median)", "days"]],
  intensity: [["median.sdii_mm", "Intensity per wet day", "mm"], ["median.rx1day_mm", "Wettest day", "mm"],
    ["median.rx5day_mm", "Wettest 5 days", "mm"], ["median.heavy_days", "Days ≥ 10 mm", "days/year"]],
  total: [["mean_mm", "Mean rainfall", "mm", "ci95_mean_mm"], ["median_mm", "Median", "mm"],
    ["imerg_random_error_mm", "IMERG error (bound)", "mm"]],
  pct_normal: [["normal_mm", "Normal (reference median)", "mm"]],
  drought: [["drought_probability_pct", "Months in drought (SPI ≤ −1)", "%", "ci95_pct"],
    ["expected_pct", "Expected in a normal climate", "%"], ["longest_drought_months", "Longest drought", "months"],
    ["last_month.spi", "SPI of the last month", ""]],
  yoy: [], mom: [],
  trend: [["sen_pct_per_decade", "Trend (Sen)", "%/decade"], ["sen_mm_per_decade", "Trend", "mm/decade"],
    ["p_hamed_rao", "p (Hamed-Rao)", ""], ["min_detectable_trend_pct_decade", "Minimum detectable", "%/decade"]],
  // Temperature
  t_mean: [["mean_c", "Mean temperature", "°C", "ci95_mean_c"], ["median_c", "Median", "°C"]],
  t_anomaly: [["normal_c", "Normal (reference mean)", "°C"], ["reference_sd_c", "Year-to-year spread (SD)", "°C"]],
  heat_months: [["hot_month_pct", "Unusually hot months (z ≥ +1)", "%", "ci95_pct"],
    ["expected_pct", "Expected in a stable climate", "%"], ["cold_month_pct", "Unusually cold months", "%", "cold_ci95_pct"],
    ["last_month.z", "z of the last month", ""]],
  t_trend: [["sen_c_per_decade", "Trend (Sen)", "°C/decade", "ci95_c_per_decade"],
    ["change_over_record_c", "Change over the record", "°C"], ["p_hamed_rao", "p (Hamed-Rao)", ""],
    ["min_detectable_trend_c_decade", "Minimum detectable", "°C/decade"]],
  hot_days: [["share_pct", "Hot days", "%", "ci95_pct"], ["expected_days_per_month", "Hot days per month", "days"],
    ["sen_days_per_decade", "Trend in yearly count", "days/decade"]],
  warm_nights: [["share_pct", "Warm nights", "%", "ci95_pct"], ["expected_days_per_month", "Warm nights per month", "days"],
    ["sen_days_per_decade", "Trend in yearly count", "days/decade"]],
  heat_waves: [["events_per_year_mean", "Heat waves per year", "events"],
    ["probability_at_least_one_pct", "Years with at least one", "%"], ["longest_run_days", "Longest run", "days"]],
  temp_extremes: [["median.txx_c", "Hottest day (TXx)", "°C"], ["median.tnx_c", "Warmest night (TNx)", "°C"],
    ["median.tnn_c", "Coldest night (TNn)", "°C"], ["median.dtr_c", "Day–night range", "°C"]],
  // Combined (A | B insights)
  heat_rain_corr: [["rho", "Heat–rain correlation (ρ)", "", "ci95_rho"],
    ["response_c_per_10pct_less_rain", "Warming per 10% less rain", "°C"], ["seasonal_pairs.rho", "Year-to-year ρ", ""]],
  hot_dry_months: [["compound_pct", "Hot and dry months", "%"], ["expected_if_independent_pct", "If independent", "%"],
    ["likelihood_factor", "Times more often", "×"]],
  hot_dry_days: [["risk_ratio", "Hot-day risk in dry stretches", "×", "ci95_risk_ratio"],
    ["hot_in_dry_stretch_pct", "Hot days inside dry stretches", "%"], ["hot_otherwise_pct", "Hot days otherwise", "%"],
    ["tmax_anomaly_dry_minus_other_c", "Tmax difference", "°C"]],
  heat_rain_map: [["cells_significant_fdr", "Cells with a significant link", "cells"],
    ["cells_warmer_and_drier", "Cells warmer and drier", "cells"], ["spatial_rho_anomaly_vs_rain", "Spatial ρ", ""]],
};

export const COLUMN_LABELS: Record<string, string> = {
  total_mm: "Total (mm)", pct_normal: "% of normal", ref_percentile: "Percentile", class: "Class",
  driest_since: "Driest since", wettest_since: "Wettest since", previous_mm: "Previous year (mm)",
  change_pct: "Change %", percentile_vs_normal_changes: "Percentile", unusual: "Unusual?", mm: "mm",
  normal_change_pct: "Normal change %", excess_vs_normal_pct: "Excess vs normal %", percentile: "Percentile",
  sdii_mm: "SDII (mm)", rx1day_mm: "Rx1day (mm)", rx5day_mm: "Rx5day (mm)", heavy_days: "Days ≥ 10 mm", value: "Value",
  mean_c: "Mean (°C)", anomaly_c: "Anomaly (°C)", z: "z", warmest_since: "Warmest since", coolest_since: "Coolest since",
  events: "Heat waves", event_days: "Days in heat waves", longest_run: "Longest run (days)",
  txx_c: "TXx (°C)", tnx_c: "TNx (°C)", tnn_c: "TNn (°C)", dtr_c: "DTR (°C)",
};

export function valueAt(result: MeasureResult, path: string): unknown {
  return path.split(".").reduce<unknown>((value, key) =>
    value !== null && typeof value === "object" ? (value as Record<string, unknown>)[key] : undefined, result);
}

/** A | B difference: probabilities/percentages in percentage points, temperatures in °C (a percentage of a
 * Celsius value is meaningless), other quantities in relative %. */
export function deltaVsA(value: unknown, reference: unknown, unit: string): { value: number; kind: string } | null {
  if (typeof value !== "number" || typeof reference !== "number" || !unit) return null;
  if (unit === "%" || unit.startsWith("%")) return { value: value - reference, kind: "pp" };
  if (unit.startsWith("°C")) return { value: value - reference, kind: unit };
  if (reference === 0) return null;
  return { value: 100 * (value - reference) / Math.abs(reference), kind: "%" };
}

export const monthList = (months: number[]) =>
  months.length === 12 ? "full year" : months.map(month => MONTHS[month - 1]).join(", ");
const yearSpan = (span: [number, number] | null) => span ? `${span[0]}–${span[1]}` : "all years";

/** One line per setting the joint analysis took from panel A instead of B. */
export function describeAdjustment(item: InsightAdjustment): string {
  if (item.field === "place") return `place ${item.from} → ${item.to}`;
  if (item.field === "months") return `months ${monthList(item.from)} → ${monthList(item.to)}`;
  return `years ${yearSpan(item.from)} → ${yearSpan(item.to)}`;
}

export function fillLabel(label: string, result: MeasureResult): string {
  return label.replace(/\{(\w+)\}/g, (_, key: string) => String(result[key] ?? ""));
}
