import type { MapRaster, PrecipitationMap, TemperatureMap } from "./trend-types";

/** Sequential blue ramp (light = little rain, dark = much rain). */
export const RAMP = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
  "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"];
/** Second sequential context: one orange hue, light (cooler) to dark (hotter), soft enough to keep the
 * base map readable underneath. */
export const HEAT_RAMP = ["#fde9dc", "#fcdbc7", "#facab0", "#f7b897", "#f4a57e", "#f09166", "#eb7c4f", "#e2683c",
  "#d25a30", "#bf4d27", "#a84320", "#8f391b"];
const rgb = (ramp: string[]) => ramp.map(hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)));
const RAMPS = new Map<string[], number[][]>([[RAMP, rgb(RAMP)], [HEAT_RAMP, rgb(HEAT_RAMP)]]);

export type RasterConfig = { show: boolean; start: string; end: string; stat: "mean" | "max" | "min" };

export function defaultRaster(): RasterConfig {
  return { show: true, start: "", end: "", stat: "mean" };
}

/** How a raster is colored: values from min to max along a ramp, read out in `unit`. */
export type RasterScale = { min: number; max: number; ramp: string[]; unit: string; opacity: number; smooth: boolean };

export function colorFor(fraction: number, ramp: string[] = RAMP): [number, number, number] {
  const stops = RAMPS.get(ramp) ?? rgb(ramp);
  const x = Math.min(Math.max(fraction, 0), 1) * (stops.length - 1);
  const i = Math.floor(x);
  const f = x - i;
  const a = stops[i];
  const b = stops[Math.min(i + 1, stops.length - 1)];
  return a.map((value, k) => Math.round(value + (b[k] - value) * f)) as [number, number, number];
}

export const isTemperatureMap = (map: MapRaster): map is TemperatureMap => "p98" in map;

/** Rain: 0 to the (shared) 98th percentile. Temperature: 2nd to 98th percentile, shared in A | B when requested. */
export function rasterScale(map: MapRaster | null, sharedMax: number | null, sharedMin: number | null = null): RasterScale {
  if (map && isTemperatureMap(map)) {
    const min = sharedMin ?? map.p2 ?? 0;
    const max = sharedMax ?? map.p98 ?? min + 1;
    // Smoothed and lighter: 55 km cells read as a soft field instead of hard blocks.
    return { min, max: Math.max(max, min + 0.5), ramp: HEAT_RAMP, unit: "°C", opacity: 0.55, smooth: true };
  }
  return { min: 0, max: sharedMax ?? Math.max(1, map?.p98_mm ?? 1), ramp: RAMP, unit: "mm", opacity: 0.78, smooth: false };
}

export function mercatorY(latitude: number): number {
  const radians = latitude * Math.PI / 180;
  return Math.log(Math.tan(Math.PI / 4 + radians / 2));
}

/** Color-scale maximum: the 98th percentile (robust to isolated extremes), shared in A | B when requested. */
export function scaleMaximum(maps: (PrecipitationMap | null)[]): number {
  const values = maps.map(map => map?.p98_mm ?? null).filter((value): value is number => value !== null);
  return values.length ? Math.max(1, ...values) : 1;
}

export function gridEdges(map: MapRaster) {
  const dLat = map.lat.length > 1 ? map.lat[1] - map.lat[0] : 0.1;
  const dLon = map.lon.length > 1 ? map.lon[1] - map.lon[0] : 0.1;
  return {
    dLat, dLon,
    south: map.lat[0] - dLat / 2, north: map.lat[map.lat.length - 1] + dLat / 2,
    west: map.lon[0] - dLon / 2, east: map.lon[map.lon.length - 1] + dLon / 2,
  };
}

/** Accumulated value of the cell under a coordinate, or null outside the grid / without data. */
export function valueAtCoordinate(map: MapRaster, latitude: number, longitude: number): number | null {
  const { dLat, dLon } = gridEdges(map);
  const i = Math.round((latitude - map.lat[0]) / dLat);
  const j = Math.round((longitude - map.lon[0]) / dLon);
  return map.z[i]?.[j] ?? null;
}
