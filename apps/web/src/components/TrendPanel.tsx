"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { analyzeTrend, loadDataset, loadPrecipitationMap, loadRegions, loadTemperatureMap } from "@/lib/api";
import { frequenciesFor, type PanelAnalysis, type PanelConfig, type PanelTools } from "@/lib/comparison";
import { canMapSelection, type MapView } from "@/lib/map-selection";
import { VARIABLE_LABELS } from "@/lib/measures";
import { isTemperatureMap, rasterScale } from "@/lib/raster";
import { hasSeasonalCoverage } from "@/lib/seasonality";
import type { DatasetInfo, Frequency, Location, MapRaster, MeasureResult, RegionsCatalog, TrendResponse } from "@/lib/trend-types";
import MeasuresPanel, { type MeasureOutcome } from "./MeasuresPanel";
import PlaceControls from "./PlaceControls";
import TrendResults from "./TrendResults";
import { RainCloud, Thermometer } from "./VariableToggle";

const SelectionMap = dynamic(() => import("./SelectionMap"), {
  ssr: false, loading: () => <p role="status">Loading selection map…</p>,
});
export type PanelPart = "all" | "map" | "series" | "measures";
type Props = {
  id: string;
  config: PanelConfig;
  onChange: (patch: Partial<PanelConfig>) => void;
  result: TrendResponse | null;
  onResult: (analysis: PanelAnalysis | null) => void;
  domain?: [number, number];
  view: MapView | null;
  onView: (view: MapView) => void;
  tools: PanelTools;
  onTools: (patch: Partial<PanelTools>) => void;
  sharedRange: { min: number | null; max: number } | null;   // shared A = B color scale, same variable only
  onRaster: (raster: MapRaster | null) => void;
  measureOutcome: MeasureOutcome | null;
  onMeasureOutcome: (outcome: MeasureOutcome | null) => void;
  measureReference: MeasureResult | null;
  /** "all": the whole panel (independent A | B). Joint A | B renders one row per part — map, series, measures —
   * under shared parameters, so both panels line up. */
  part?: PanelPart;
  /** Name of the panel whose selection this one mirrors (joint mode): the map shows it but cannot change it. */
  follows?: string;
  /** Joint mode: each increment runs this panel's analysis (the shared "Analyze A and B" button). */
  runToken?: number;
};
const STAT_LABELS = { mean: "Daily mean", max: "Daytime maximum", min: "Night-time minimum" } as const;
const FREQUENCY_OPTIONS: Record<Frequency, string> = {
  daily: "Daily values (mm)", weekly: "Weekly accumulation (mm)",
  monthly: "Monthly accumulation (mm)", annual: "Annual accumulation (mm)",
};
const TEMPERATURE_FREQUENCY_OPTIONS: Record<Frequency, string> = {
  daily: "Daily means (°C)", weekly: "Weekly means (°C)", monthly: "Monthly means (°C)", annual: "Annual means (°C)",
};
const message = (error: unknown) => error instanceof Error ? error.message : "The request failed. Please retry.";

export default function TrendPanel({ id, config, onChange, result, onResult, domain, view, onView, tools, onTools,
  sharedRange, onRaster, measureOutcome, onMeasureOutcome, measureReference, part = "all", follows, runToken = 0 }: Props) {
  const [info, setInfo] = useState<DatasetInfo | null>(null);
  const [regions, setRegions] = useState<RegionsCatalog | null>(null);
  const [dataError, setDataError] = useState("");
  const [regionsError, setRegionsError] = useState("");
  const [error, setError] = useState<{ config: PanelConfig; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [pendingConfig, setPendingConfig] = useState<PanelConfig | null>(null);
  const pending = pendingConfig === config;
  const [slow, setSlow] = useState(false);
  const request = useRef<AbortController | null>(null);
  const temperature = tools.measure.variable === "temperature";
  useEffect(() => {
    const controller = new AbortController();
    void loadDataset(config.provider, controller.signal).then(data => {
      if (!controller.signal.aborted) { setInfo(data); setDataError(""); }
    }).catch(error => { if (!controller.signal.aborted) setDataError(message(error)); });
    if (part === "all") {
      void loadRegions(config.provider, controller.signal).then(data => {
        if (!controller.signal.aborted) { setRegions(data); setRegionsError(""); }
      }).catch(error => { if (!controller.signal.aborted) setRegionsError(message(error)); });
    }
    return () => controller.abort();
  }, [config.provider, attempt, part]);
  useEffect(() => () => { request.current?.abort(); }, []);
  const showsMap = part === "all" || part === "map";
  const [raster, setRaster] = useState<MapRaster | null>(null);
  const [rasterError, setRasterError] = useState("");
  const { show: rasterShown, start: rasterStart, end: rasterEnd, stat } = tools.raster;
  useEffect(() => {
    if (!showsMap || !rasterShown || Boolean(rasterStart) !== Boolean(rasterEnd) || (rasterStart && rasterStart > rasterEnd)) return;
    const controller = new AbortController();
    const load: Promise<MapRaster> = temperature
      ? loadTemperatureMap(rasterStart, rasterEnd, stat, controller.signal)
      : loadPrecipitationMap(rasterStart, rasterEnd, controller.signal);
    void load.then(data => {
      if (!controller.signal.aborted) { setRaster(data); setRasterError(""); onRaster(data); }
    }).catch(error => { if (!controller.signal.aborted) setRasterError(message(error)); });
    return () => controller.abort();
  }, [showsMap, temperature, rasterShown, rasterStart, rasterEnd, stat, onRaster]);
  // A layer of the other variable (still loading after a switch) is never drawn with this variable's colors.
  const visibleRaster = rasterShown && raster && isTemperatureMap(raster) === temperature ? raster : null;
  const scale = rasterScale(visibleRaster, sharedRange?.max ?? null, sharedRange?.min ?? null);
  useEffect(() => {
    if (!pending) return;
    const timer = window.setTimeout(() => setSlow(true), 5000);
    return () => window.clearTimeout(timer);
  }, [pending]);

  const select = useCallback((location: Location | null) => {
    onChange({ location, ...(location?.type === "region"
      ? { municipalityLayer: location.code === "00" ? "" : location.code.slice(0, 2) } : {}) });
  }, [onChange]);
  const start = config.start || info?.start_date || "";
  // Series and statistics use IMERG Final only; preliminary Late days stay on the maps.
  const seriesEnd = info?.final_end || info?.end_date;
  const end = config.end || seriesEnd || "";
  const seasonalAllowed = config.frequency === "monthly" && hasSeasonalCoverage(info, start, end);
  const location = config.location;
  const prefix = `panel-${id}`;

  async function run() {
    if (!location || !info || pending) return;
    if (start > end) { setError({ config, message: "Start date must not be after end date." }); return; }
    if (location.type === "bbox" && (location.west >= location.east || location.south >= location.north)) {
      setError({ config, message: "Rectangle requires west < east and south < north." }); return;
    }
    const submitted = config;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setError(null); setPendingConfig(config); setSlow(false); onResult(null);
    try {
      const data = await analyzeTrend({ provider: config.provider, location, start_date: start, end_date: end,
        frequency: config.frequency, remove_seasonality: seasonalAllowed && config.seasonal }, controller.signal);
      if (!controller.signal.aborted) onResult({ config: submitted, result: data });
    } catch (error) {
      if (!controller.signal.aborted) setError({ config: submitted, message: message(error) });
    } finally {
      if (!controller.signal.aborted && request.current === controller) setPendingConfig(null);
    }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    void run();
  }
  // The shared button bumps runToken; the latest run function is kept in a ref so the effect fires once per click.
  const runRef = useRef(run);
  useEffect(() => { runRef.current = run; });
  useEffect(() => {
    if (runToken > 0 && part === "series") void runRef.current();
  }, [runToken, part]);

  const title = <h2 className={`panel-title ${tools.measure.variable}`}>Panel {id}
    <span className="variable-badge">{temperature ? <Thermometer /> : <RainCloud />}{VARIABLE_LABELS[tools.measure.variable]}</span></h2>;

  const sourceBlock = <>
    <label>Data source
      <select value={config.provider} onChange={event => {
        const provider = event.target.value as PanelConfig["provider"];
        onChange({ provider, start: "", end: "", seasonal: false,
          frequency: frequenciesFor(provider).includes(config.frequency) ? config.frequency : "monthly" });
      }}>
        {temperature ? <>
          <option value="local_temperature">Local NASA files — MERRA-2 Monthly (1998–2025)</option>
          <option value="local_temperature_daily">Local NASA files — MERRA-2 Daily mean (2014–2025)</option>
        </> : <>
          <option value="local">Local NASA files — IMERG Daily V07 (2014→, Final + Late)</option>
          <option value="local_monthly">Local NASA files — IMERG Monthly V07 (1998–2025)</option>
          <option value="earth_engine">Google Earth Engine — IMERG Monthly V07</option>
        </>}
      </select>
    </label>
    <p className="muted">{temperature
      ? "2-m air temperature from the MERRA-2 reanalysis, 0.5° × 0.625° grid (~55 km)."
      : "No automatic provider substitution. Daily and monthly products are not assumed equivalent."}</p>
    {!info && !dataError && <p role="status">Loading dataset information…</p>}
    {dataError && <div className="error" role="alert">{dataError}</div>}
    {(dataError || regionsError) && <button type="button" className="secondary" onClick={() => setAttempt(value => value + 1)}>Retry data and regions</button>}
    {info && <details className="dataset-details">
      <summary>Dataset coverage and provenance</summary>
      <p>{info.definition}</p><p>{info.product}. Grid: {info.resolution_deg}°.</p>
      <p>{info.available_days === null ? "Catalog window; actual coverage checked on query." : `${info.available_days} available days.`}</p>
      <ul>{info.available_periods.map(period => <li key={period.start_date}>{period.start_date} to {period.end_date}</li>)}</ul>
      {!temperature && <p>{info.late_from ? `Series and statistics end on ${info.final_end} (IMERG Final). Preliminary IMERG Late from ${info.late_from} to ${info.end_date} is shown only on the maps: it overestimates rainfall by ~18% and cannot be corrected.` : "No preliminary Late days reported in this dataset."}</p>}
      {info.notes && <p>{info.notes}</p>}
    </details>}
  </>;

  // Joint mode keeps the map dates in the shared parameters, so each map only shows its layer and legend.
  const datesHere = part === "all";
  const layerBlock = <fieldset className="map-layer">
    <legend>Map colors <span className="scope-tag">map only</span></legend>
    <label className="checkbox"><input type="checkbox" checked={rasterShown}
      onChange={event => onTools({ raster: { ...tools.raster, show: event.target.checked } })} />
      {temperature ? "Color the map by temperature (MERRA-2 daily, 2014-06 → 2025-09)" : "Color the map by accumulated rainfall (local daily product)"}</label>
    {rasterShown && (temperature || datesHere) && <div className="fields">
      {temperature && <label>Temperature<select value={stat} onChange={event => onTools({ raster: { ...tools.raster, stat: event.target.value as typeof stat } })}>
        {(Object.keys(STAT_LABELS) as (keyof typeof STAT_LABELS)[]).map(key => <option key={key} value={key}>{STAT_LABELS[key]}</option>)}
      </select></label>}
      {datesHere && <>
        <label htmlFor={`${prefix}-map-start`}>Map period from<input id={`${prefix}-map-start`} type="date"
          value={rasterStart || raster?.start_date || ""} onChange={event => onTools({ raster: { ...tools.raster, start: event.target.value, end: rasterEnd || raster?.end_date || event.target.value } })} /></label>
        <label htmlFor={`${prefix}-map-end`}>Map period to<input id={`${prefix}-map-end`} type="date"
          value={rasterEnd || raster?.end_date || ""} onChange={event => onTools({ raster: { ...tools.raster, end: event.target.value, start: rasterStart || raster?.start_date || event.target.value } })} /></label>
      </>}
    </div>}
    {rasterShown && datesHere && <p className="muted">These dates only change the colors on the map{temperature ? "" : " (daily product, may include preliminary days)"}. They do not filter the time series.</p>}
    {rasterShown && rasterError && <p className="error" role="alert">{rasterError}</p>}
  </fieldset>;

  const mapBlock = <>
    {follows && <p className="sr-only" role="status">Panel {id} follows panel {follows}&rsquo;s selection.</p>}
    <SelectionMap mode={config.mode} location={location} municipalityLayer={config.municipalityLayer}
      onSelection={select} view={view} onView={onView} raster={visibleRaster} scale={scale} readOnly={Boolean(follows)} />
    {visibleRaster && <div className="map-legend" aria-label="Map color scale">
      <p>{temperature ? `${STAT_LABELS[stat]} temperature, averaged over the dates (°C)` : "Accumulated precipitation (mm)"}{sharedRange ? " · shared scale A = B" : ""}</p>
      <div className="ramp" style={{ background: `linear-gradient(to right, ${scale.ramp.join(",")})` }} />
      <div className="ramp-ticks">
        <span>{temperature ? `≤ ${scale.min.toFixed(0)}` : "0"}</span><span>{((scale.min + scale.max) / 2).toFixed(0)}</span><span>≥ {scale.max.toFixed(0)}</span>
      </div>
      <p className="muted">{visibleRaster.start_date} to {visibleRaster.end_date} · {visibleRaster.days} days ·
        {temperature ? " scale = 2nd–98th percentile · smoothed from MERRA-2 cells of 0.5° × 0.625° (~55 km)." : " scale maximum = 98th percentile."}
        {visibleRaster.late_days ? ` Includes ${visibleRaster.late_days} preliminary IMERG Late days (from ${visibleRaster.late_from}).` : temperature ? "" : " Final data only."}
        {visibleRaster.missing_days ? ` ${visibleRaster.missing_days} days without data are not counted.` : ""}</p>
    </div>}
    {layerBlock}
  </>;

  const options = temperature ? TEMPERATURE_FREQUENCY_OPTIONS : FREQUENCY_OPTIONS;
  const trendBlock = <>
    <fieldset>
      <legend>Series dates</legend>
      <div className="fields">
        <label htmlFor={`${prefix}-start`}>Series from<input id={`${prefix}-start`} type="date" min={info?.start_date} max={seriesEnd} required value={start} onChange={event => onChange({ start: event.target.value })} /></label>
        <label htmlFor={`${prefix}-end`}>Series to<input id={`${prefix}-end`} type="date" min={info?.start_date} max={seriesEnd} required value={end} onChange={event => onChange({ end: event.target.value })} /></label>
      </div>
      {info && <p className="muted">Available for series: {info.start_date} to {seriesEnd}{temperature ? "" : " (IMERG Final)"}.</p>}
      <label>Values shown<select value={config.frequency} onChange={event => onChange({ frequency: event.target.value as PanelConfig["frequency"], seasonal: false })}>
        {frequenciesFor(config.provider).map(frequency => <option key={frequency} value={frequency}>{options[frequency]}</option>)}
      </select></label>
      {(config.frequency === "daily" || config.frequency === "weekly") && <p className="muted">Daily and weekly views are descriptive; use monthly/annual or the statistical analyses below for conclusions.</p>}
      <label className="checkbox"><input type="checkbox" disabled={!seasonalAllowed} checked={seasonalAllowed && config.seasonal}
        onChange={event => onChange({ seasonal: event.target.checked })} />Remove monthly seasonality (monthly view)</label>
      <p className="muted">At least two complete observations per calendar month are required. The API verifies actual coverage{temperature ? "." : "; Late never enters the baseline."}</p>
    </fieldset>
    <button type="submit" disabled={!info || !canMapSelection(location) || pending || info.configured === false}>Get time series {id}</button>
  </>;
  const status = <>
    {pending && <p role="status">{slow ? "The API is taking longer than usual; extraction can take up to two minutes." : `Analyzing ${temperature ? "temperature" : "precipitation"}…`}</p>}
    {error?.config === config && <pre className="error" role="alert">{error.message}</pre>}
  </>;
  const results = result ? <TrendResults result={result} domain={domain} />
    : !pending && <p className="empty">{part === "series"
      ? `Press “Analyze A and B” in the parameters above to draw panel ${id}'s series.`
      : "Results appear here: chart, totals and the trend of the series. They are cleared when the place or settings change."}</p>;
  const measures = <MeasuresPanel id={id} config={tools.measure} onChange={measure => onTools({ measure })} place={location}
    outcome={measureOutcome} onOutcome={onMeasureOutcome} reference={measureReference} step={part === "all" ? 4 : undefined} />;

  if (part === "map") {
    return <section className={`analysis-panel theme-${tools.measure.variable}`} aria-label={`Panel ${id} map`}>{title}<div className="panel-step">{sourceBlock}{mapBlock}</div></section>;
  }
  if (part === "series") {
    return <section className={`analysis-panel theme-${tools.measure.variable}`} aria-label={`Panel ${id} series`}>{title}<div className="panel-step">{status}{results}</div></section>;
  }
  if (part === "measures") {
    return <section className={`analysis-panel panel-measures theme-${tools.measure.variable}`} aria-label={`Panel ${id} measures`}><div className="panel-step">{measures}</div></section>;
  }
  const step = (n: number, text: string) => <h3 className="step-title"><span className="step-number" aria-hidden="true">{n}</span>{text}</h3>;
  const quantity = temperature ? "temperature" : "rainfall";
  return (
    <section className={`analysis-panel theme-${tools.measure.variable}`} aria-label={`Panel ${id}`}>
      {title}
      <section className="panel-step" aria-label={`Panel ${id}: data source`}>
        {step(1, "Data source")}
        {sourceBlock}
      </section>
      <section className="panel-step" aria-label={`Panel ${id}: place and map`}>
        {step(2, "Place on the map")}
        <p className="step-intro">Pick a point, draw an area or choose a state or municipality. The time series (step 3) and the statistical analyses (step 4) use this place.</p>
        <PlaceControls config={config} onChange={onChange} regions={regions} regionsError={regionsError} />
        {mapBlock}
        {!location && <p role="status">Select a place on the map to continue.</p>}
      </section>
      <section className="panel-step" aria-label={`Panel ${id}: time series`}>
        {step(3, "Time series of the selected place")}
        <p className="step-intro">Extracts the {quantity} over time for the place from step 2 and estimates its trend for the dates below.
          {" "}These dates are independent from the map dates.</p>
        <form onSubmit={submit}>
          {trendBlock}
          {status}
        </form>
        {results}
      </section>
      {measures}
    </section>
  );
}
