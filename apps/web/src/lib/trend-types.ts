export type Point = { type: "point"; latitude: number; longitude: number };
export type Bounds = { west: number; south: number; east: number; north: number };
export type RegionSelection = { type: "region"; code: string };
export type PolygonSelection = {
  type: "polygon";
  geometry: GeoJSON.Polygon | GeoJSON.MultiPolygon;
  name?: string;
};
export type Location = Point | ({ type: "bbox" } & Bounds) | RegionSelection | PolygonSelection;
export type RegionInfo = {
  code: string;
  name: string;
  level: "pais" | "estado" | "municipio";
  area_km2: number;
};
export type RegionsCatalog = {
  country: RegionInfo;
  states: (RegionInfo & { municipalities: RegionInfo[] })[];
  source: string;
  method: string;
};
export type SelectedLocation = Point | ({ type: "bbox" } & Bounds) | PolygonSelection
  | ({ type: "region"; method: string } & RegionInfo);
export type Frequency = "daily" | "weekly" | "monthly" | "annual";
export type DataProvider = "earth_engine" | "local" | "local_monthly" | "local_temperature" | "local_temperature_daily";
export const isTemperatureProvider = (provider: DataProvider) => provider.startsWith("local_temperature");
export type DatasetInfo = {
  id: string;
  name: string;
  definition: string;
  source: string;
  units: string;
  start_date: string;
  end_date: string;
  available_days: number | null;
  available_periods: { start_date: string; end_date: string }[];
  bbox: Bounds;
  resolution_deg: number;
  seasonality_available: boolean;
  provider?: DataProvider;
  product?: string;
  configured?: boolean;
  coverage_verified?: boolean;
  notes?: string;
  late_from?: string | null;
  preliminary_days?: number;
  /** Last IMERG Final day: series and statistics stop here; maps may go further with Late. */
  final_end?: string | null;
};
export type TrendRequest = {
  provider: DataProvider;
  location: Location;
  start_date: string;
  end_date: string;
  frequency: Frequency;
  remove_seasonality: boolean;
};
export type SeriesValue = {
  date: string;
  value: number | null;
  raw_value: number | null;
  trend_value: number | null;
  valid_days: number;
  expected_days: number;
  analysis_value: number | null;
  final_days: number;
  late_days: number;
  quality: "final" | "preliminary" | "mixed" | "missing";
};
export type MKResult = {
  tau: number;
  p_value: number;
  sen_slope_per_decade: number;
  significant: boolean;
};
export type TrendResponse = {
  series: SeriesValue[];
  trend: {
    ols: {
      slope_per_decade: number;
      confidence_interval_95: [number, number];
      p_value: number;
      r_squared: number;
      significant: boolean;
    };
    mann_kendall: MKResult;
    seasonal_mann_kendall: MKResult | null;
  } | null;
  significant: boolean | null;
  meta: {
    provider: DataProvider;
    product: string;
    original_units: string;
    cached: boolean;
    coverage_basis: string;
    source: string;
    units: string;
    frequency: Frequency;
    remove_seasonality: boolean;
    start_date: string;
    end_date: string;
    n: number;
    observed_days: number;
    missing_days: number;
    coverage: number;
    n_cells: number | null;
    location: SelectedLocation;
    alpha: number;
    displayed_periods: number;
    preliminary_days: number;
    late_from: string | null;
    area_km2: number | null;
    area_basis: string | null;
  };
  descriptive: {
    total_mm: number | null;
    mean_mm: number | null;
    max_mm: number | null;
    max_date: string | null;
    mean_c?: number | null;   // temperature series: means, never totals
    min_c?: number | null;
    max_c?: number | null;
    min_date?: string | null;
    complete_periods: number;
    includes_preliminary: boolean;
    area_km2: number | null;
  };
  warnings: string[];
};
export type PrecipitationMap = {
  lat: number[];
  lon: number[];
  z: (number | null)[][];
  start_date: string;
  end_date: string;
  days: number;
  missing_days: number;
  late_days: number;
  late_from: string | null;
  p98_mm: number | null;
  max_mm: number | null;
  units: string;
  product: string;
};
/** Mean daily temperature per MERRA-2 cell; same grid shape as the precipitation map. */
export type TemperatureMap = Omit<PrecipitationMap, "p98_mm" | "max_mm"> & {
  p2: number | null;
  p98: number | null;
  stat: "mean" | "max" | "min";
};
export type MapRaster = PrecipitationMap | TemperatureMap;
export type MeasureScale = "daily" | "monthly";
export type Variable = "precipitation" | "temperature";
export type MeasureInfo = {
  id: string;
  name: string;
  question: string;
  unit: string;
  scale: MeasureScale;
  method: string;
  high: number;
  medium: number;
  parameters: string[];
  caveat: string;
  available: boolean;
  available_years: [number, number] | null;
  reason: string;
  variable?: Variable | "combined";   // absent in older catalogs: precipitation
  sources?: string[];
};
export type Season = "rainy" | "dry";
export type MeasureRequest = {
  measure: string;
  place: Location;
  months: number[];
  season: Season | null;
  period: [number, number];
  threshold: number;
  days: number;
  scale: number;
  percentile?: number;
  temp_threshold?: number | null;
  min_run?: number;
};
export type MeasureResult = {
  measure: string;
  measure_id: string;
  place: string;
  n_years: number;
  confidence: "high" | "medium" | "low" | "unavailable";
  confidence_note: string;
  method: string;
  scale: MeasureScale;
  product: string;
  months?: string;
  caveat?: string;
  reading?: string;
  data_until?: string;
  significant?: boolean;
  ci_includes_interannual_variability?: boolean;
  resolution?: { area_km2: number; cells_touched: number; equivalent_cells: number; warning?: string };
  by_year?: Record<string, number | Record<string, number | string | boolean | null>>;
  by_month?: Record<string, Record<string, number | string | boolean | null>>;
  longest_dry_spell_by_year?: Record<string, number>;
  [key: string]: unknown;
};

/** One A | B panel as the insights endpoint sees it. */
export type InsightSide = {
  variable: Variable;
  place: Location;
  months: number[];
  season: Season | null;
  period: [number, number] | null;
};
export type InsightAlign = "a" | "own";
export type InsightRequest = { a: InsightSide; b: InsightSide; percentile: number; days: number; scale: number; align: InsightAlign };
export type InsightAdjustment =
  | { field: "place"; from: string; to: string }
  | { field: "months"; from: number[]; to: number[] }
  | { field: "years"; from: [number, number] | null; to: [number, number] | null };
export type Insight = {
  measure_id: string;
  name: string;
  question: string;
  scale: MeasureScale;
  relevant: boolean;
  shown: boolean;
  reason: string;
  result: MeasureResult | null;
};
export type InsightResponse = {
  applicable: boolean;
  note?: string;
  temperature_panel?: "A" | "B";
  months?: number[];
  season?: Season | null;
  period?: [number, number] | null;
  same_place?: boolean;
  align?: InsightAlign;
  adjustments?: InsightAdjustment[];
  insights: Insight[];
};

export type ClimographMonth = {
  month: number;
  precipitation_mm: number;
  temperature_c: number;
  temperature_min_c: number;
  temperature_max_c: number;
  years: number;
};
export type ClimographResponse = {
  place: string;
  enough: boolean;
  message?: string;
  months_available?: number;
  span: string;
  months?: ClimographMonth[];
  years?: number;
  annual_precipitation_mm?: number;
  annual_temperature_c?: number;
  wettest_month?: number;
  warmest_month?: number;
  products?: string;
  note?: string;
};
