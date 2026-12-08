import type { Location } from "./trend-types";
import type { PanelConfig } from "./comparison";

export function mapLayerPolicy(mode: PanelConfig["mode"]) {
  return { states: 410, municipalities: 420, selection: 430, boundariesInteractive: mode === "region" };
}

export type MapView = { latitude: number; longitude: number; zoom: number };

export function canMapSelection(location: Location | null): boolean {
  if (!location) return false;
  if (location.type === "point") return Number.isFinite(location.latitude) && Number.isFinite(location.longitude)
    && Math.abs(location.latitude) <= 90 && Math.abs(location.longitude) <= 180;
  if (location.type === "bbox") return [location.west, location.east, location.south, location.north].every(Number.isFinite)
    && location.west < location.east && location.south < location.north
    && location.west >= -180 && location.east <= 180 && location.south >= -90 && location.north <= 90;
  return true;
}

export function sameView(a: MapView, b: MapView): boolean {
  return a.zoom === b.zoom && Math.abs(a.latitude - b.latitude) < 1e-6
    && Math.abs(a.longitude - b.longitude) < 1e-6;
}

export function drawnSelection(geometry: GeoJSON.Geometry, rectangle: boolean): Location | null {
  if (geometry.type !== "Polygon" && geometry.type !== "MultiPolygon") return null;
  if (!rectangle) return { type: "polygon", geometry, name: "Drawn polygon" };
  const points = geometry.type === "Polygon" ? geometry.coordinates.flat() : geometry.coordinates.flat(2);
  if (!points.length) return null;
  return { type: "bbox", west: Math.min(...points.map(p => p[0])), east: Math.max(...points.map(p => p[0])),
    south: Math.min(...points.map(p => p[1])), north: Math.max(...points.map(p => p[1])) };
}
