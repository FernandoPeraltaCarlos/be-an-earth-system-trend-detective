import { defaultMeasure, type MeasureConfig } from "./measures.ts";
import { defaultRaster, isTemperatureMap, scaleMaximum, type RasterConfig } from "./raster.ts";
import type { DataProvider, DatasetInfo, Frequency, Location, MapRaster, PrecipitationMap, TrendResponse } from "./trend-types";

export type PanelConfig = {
  provider: DataProvider;
  mode: "point" | "bbox" | "region" | "polygon";
  location: Location | null;
  start: string;
  end: string;
  frequency: Frequency;
  seasonal: boolean;
  municipalityLayer: string;
};
export type PanelAnalysis = { config: PanelConfig; result: TrendResponse };

export function resultForConfig(analysis: PanelAnalysis | null, config: PanelConfig): TrendResponse | null {
  return analysis?.config === config ? analysis.result : null;
}

export function defaultPanel(): PanelConfig {
  return { provider: "local", mode: "point", location: { type: "point", latitude: 19.4326, longitude: -99.1332 },
    start: "", end: "", frequency: "monthly", seasonal: false, municipalityLayer: "" };
}

export function copyPanel(config: PanelConfig): PanelConfig {
  return structuredClone(config);
}

/** Panel `config` showing `leader`'s place (joint A | B): selection mode, place and municipal layer. */
export function followPlace(config: PanelConfig, leader: PanelConfig): PanelConfig {
  return { ...config, mode: leader.mode, location: leader.location, municipalityLayer: leader.municipalityLayer };
}

/** Joint A | B: one place and one time window for both panels; each keeps its own data source. */
export function jointConfig(config: PanelConfig, leader: PanelConfig, window: { start: string; end: string },
  frequencies: Frequency[]): PanelConfig {
  const frequency = frequencies.includes(leader.frequency) ? leader.frequency : frequencies.includes("monthly") ? "monthly" : frequencies[0];
  return { ...followPlace(config, leader), start: window.start, end: window.end, frequency,
    seasonal: frequency === "monthly" && leader.seasonal };
}

/** Shared A = B color range, only for two layers of the same variable: rain 0..max p98, temperature min p2..max p98. */
export function sharedRange(a: MapRaster | null, b: MapRaster | null): { min: number | null; max: number } | null {
  if (!a || !b || isTemperatureMap(a) !== isTemperatureMap(b)) return null;
  if (isTemperatureMap(a) && isTemperatureMap(b)) {
    const lows = [a.p2, b.p2].filter((v): v is number => v !== null);
    const highs = [a.p98, b.p98].filter((v): v is number => v !== null);
    return lows.length && highs.length ? { min: Math.min(...lows), max: Math.max(...highs) } : null;
  }
  return { min: null, max: scaleMaximum([a as PrecipitationMap, b as PrecipitationMap]) };
}

/** Map layer and measure settings: kept apart so changing them never discards a trend result. */
export type PanelTools = { raster: RasterConfig; measure: MeasureConfig };

export function defaultTools(): PanelTools {
  return { raster: defaultRaster(), measure: defaultMeasure() };
}

/** Daily and weekly views exist only for the local daily products (IMERG daily, MERRA-2 daily). */
export function frequenciesFor(provider: DataProvider): Frequency[] {
  return provider === "local" || provider === "local_temperature_daily"
    ? ["daily", "weekly", "monthly", "annual"] : ["monthly", "annual"];
}

/** Frequencies both joint panels can show. */
export function sharedFrequencies(a: DataProvider, b: DataProvider): Frequency[] {
  return frequenciesFor(a).filter(frequency => frequenciesFor(b).includes(frequency));
}

/** Default provider when a panel switches variable. */
export const DEFAULT_PROVIDER = { precipitation: "local", temperature: "local_temperature" } as const;

/** Joint time window, always inside the span both datasets cover (series end at their last Final day), so both
 * panels draw the same dates: the explicit dates clamped to that span, else the whole span. */
export function jointWindow(config: PanelConfig, a: DatasetInfo | null, b: DatasetInfo | null): { start: string; end: string } {
  const starts = [a?.start_date, b?.start_date].filter((value): value is string => Boolean(value));
  const ends = [a?.final_end || a?.end_date, b?.final_end || b?.end_date].filter((value): value is string => Boolean(value));
  const first = starts.length ? starts.sort().at(-1)! : "";
  const last = ends.length ? ends.sort()[0] : "";
  const clamp = (value: string) => !value ? value : first && value < first ? first : last && value > last ? last : value;
  return { start: clamp(config.start) || first, end: clamp(config.end) || last };
}

export function percentChange(a: number | null, b: number | null): number | null {
  if (a === null || b === null || !Number.isFinite(a) || !Number.isFinite(b) || a <= 0) return null;
  return (b - a) / a * 100;
}

export function percentComparable(a: TrendResponse, b: TrendResponse): boolean {
  const keys = ["provider", "product", "start_date", "end_date", "frequency", "units", "remove_seasonality", "coverage"] as const;
  return keys.every(key => a.meta[key] === b.meta[key])
    && a.meta.coverage === 1 && b.meta.coverage === 1
    && a.descriptive.complete_periods === b.descriptive.complete_periods
    && a.series.length === b.series.length
    && a.series.every((row, index) => row.date === b.series[index].date
      && (row.value === null) === (b.series[index].value === null)
      && row.late_days === b.series[index].late_days);
}

export function sharedDomain(a: TrendResponse, b: TrendResponse): [number, number] | undefined {
  if (a.meta.units !== b.meta.units || a.meta.remove_seasonality !== b.meta.remove_seasonality
    || a.meta.frequency !== b.meta.frequency) return undefined;
  const values = [...a.series, ...b.series].flatMap(row => [row.value, row.trend_value])
    .filter((value): value is number => value !== null && Number.isFinite(value));
  if (!values.length) return undefined;
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const padding = (max - min || 1) * 0.05;
  return [min < 0 ? min - padding : 0, max + padding];
}
