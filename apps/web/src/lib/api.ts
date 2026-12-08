import { isTemperatureProvider } from "./trend-types";
import type { ClimographResponse, DataProvider, DatasetInfo, InsightRequest, Location, TemperatureMap, InsightResponse, MeasureInfo, MeasureRequest, MeasureResult, PrecipitationMap, RegionsCatalog, TrendRequest, TrendResponse } from "./trend-types";

async function request(path: string, init: RequestInit = {}): Promise<unknown> {
  const baseUrl = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/+$/, "");
  if (!baseUrl) {
    throw new Error("NEXT_PUBLIC_API_URL is missing. Configure it and restart or rebuild the frontend.");
  }

  let response: Response;
  let text: string;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      ...init,
      signal: init.signal
        ? AbortSignal.any([init.signal, AbortSignal.timeout(120_000)])
        : AbortSignal.timeout(120_000),
    });
    text = await response.text();
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new Error("The API did not respond within 2 minutes. Please try again.");
    }
    throw new Error("Could not reach the API. Check that it is running and that CORS allows this website.");
  }

  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    throw new Error(`The API returned a non-JSON response (HTTP ${response.status}). Check the API URL and server logs.`);
  }
  if (!response.ok) {
    throw new Error(`API error (HTTP ${response.status}):\n${JSON.stringify(body, null, 2)}`);
  }
  return body;
}

export async function loadDataset(provider: DataProvider, signal: AbortSignal): Promise<DatasetInfo> {
  const variable = isTemperatureProvider(provider) ? "temperature" : "precipitation";
  return (await request(`/api/v1/datasets/${variable}?provider=${provider}`, { signal })) as DatasetInfo;
}

export async function loadRegions(provider: DataProvider, signal: AbortSignal): Promise<RegionsCatalog> {
  return (await request(`/api/v1/regions?provider=${provider}`, { signal })) as RegionsCatalog;
}

export async function analyzeTrend(data: TrendRequest, signal?: AbortSignal): Promise<TrendResponse> {
  return (await request("/api/v1/trend", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal,
  })) as TrendResponse;
}

export async function loadBoundaries(state: string | null, signal: AbortSignal): Promise<GeoJSON.FeatureCollection> {
  const path = state === null ? "states" : `municipalities/${encodeURIComponent(state)}`;
  return await request(`/api/v1/boundaries/${path}`, { signal }) as GeoJSON.FeatureCollection;
}

export async function loadPrecipitationMap(start: string, end: string, signal: AbortSignal): Promise<PrecipitationMap> {
  const query = start && end ? `?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}` : "";
  return await request(`/api/v1/map/precipitation${query}`, { signal }) as PrecipitationMap;
}

export async function loadTemperatureMap(start: string, end: string, stat: string, signal: AbortSignal): Promise<TemperatureMap> {
  const range = start && end ? `start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&` : "";
  return await request(`/api/v1/map/temperature?${range}stat=${encodeURIComponent(stat)}`, { signal }) as TemperatureMap;
}

export async function loadMeasures(signal: AbortSignal): Promise<MeasureInfo[]> {
  return await request("/api/v1/measures", { signal }) as MeasureInfo[];
}

export async function runMeasure(data: MeasureRequest, signal?: AbortSignal): Promise<MeasureResult> {
  return await request("/api/v1/measure", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal,
  }) as MeasureResult;
}

export async function runInsights(data: InsightRequest, signal?: AbortSignal): Promise<InsightResponse> {
  return await request("/api/v1/insights", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal,
  }) as InsightResponse;
}

export async function loadClimograph(place: Location, start: string, end: string, signal?: AbortSignal): Promise<ClimographResponse> {
  return await request("/api/v1/climograph", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ place, start, end }),
    signal,
  }) as ClimographResponse;
}
