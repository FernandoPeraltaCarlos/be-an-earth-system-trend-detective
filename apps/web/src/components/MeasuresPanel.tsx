"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { loadMeasures, runMeasure } from "@/lib/api";
import {
  COLUMN_LABELS, MAIN_FIGURES, MONTHS, MONTH_PRESETS, NO_MONTHS, THRESHOLD_MEASURES, UI_MEASURES, VARIABLE_LABELS,
  applyPreset, deltaVsA, fillLabel, measureKey, measureRequest, measureYears, presetLabel, seasonHalf, seasonMonths,
  toggleMonth, valueAt,
  type MeasureConfig,
} from "@/lib/measures";
import type { Location, MeasureInfo, MeasureResult } from "@/lib/trend-types";

export type MeasureOutcome = { key: string; result: MeasureResult };

type Props = {
  id: string;
  config: MeasureConfig;
  onChange: (config: MeasureConfig) => void;
  place: Location | null;
  outcome: MeasureOutcome | null;
  onOutcome: (outcome: MeasureOutcome | null) => void;
  reference: MeasureResult | null;   // Panel A's result, shown as a difference in panel B
  /** Step number when shown as a numbered step of the panel (independent layout). */
  step?: number;
};

const format = (value: number, digits = 1) => value.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
const message = (error: unknown) => error instanceof Error ? error.message : "The request failed. Please retry.";

let catalogRequest: Promise<MeasureInfo[]> | null = null;
export function sharedCatalog(): Promise<MeasureInfo[]> {
  catalogRequest ??= loadMeasures(AbortSignal.timeout(60_000)).catch(error => { catalogRequest = null; throw error; });
  return catalogRequest;
}

export default function MeasuresPanel({ id, config, onChange, place, outcome, onOutcome, reference, step }: Props) {
  const [catalog, setCatalog] = useState<MeasureInfo[] | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [pendingKey, setPendingKey] = useState("");
  const [error, setError] = useState<{ key: string; message: string } | null>(null);
  const request = useRef<AbortController | null>(null);
  const key = measureKey(config, place);
  const result = outcome?.key === key ? outcome.result : null;
  const info = catalog?.find(item => item.id === config.measure);
  const years = measureYears(config, info);
  const span = info?.available_years;
  const yearOptions = span ? Array.from({ length: span[1] - span[0] + 1 }, (_, index) => span[0] + index) : [];
  const monthsDisabled = NO_MONTHS.includes(config.measure);

  useEffect(() => {
    let active = true;
    sharedCatalog().then(data => { if (active) setCatalog(data); })
      .catch(error => { if (active) setCatalogError(message(error)); });
    return () => { active = false; };
  }, []);
  useEffect(() => () => request.current?.abort(), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!place || !info) return;
    const body = measureRequest(config, place, info);
    if (!body) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setPendingKey(key); setError(null);
    try {
      const data = await runMeasure(body, controller.signal);
      if (!controller.signal.aborted) onOutcome({ key, result: data });
    } catch (failure) {
      if (!controller.signal.aborted) setError({ key, message: message(failure) });
    } finally {
      if (request.current === controller) setPendingKey("");
    }
  }

  const option = (measure: MeasureInfo) => <option key={measure.id} value={measure.id} disabled={!measure.available}>
    {measure.name}{measure.available ? "" : " (data missing)"}</option>;
  const group = (scale: "daily" | "monthly") => {
    const items = UI_MEASURES[config.variable].map(item => catalog?.find(measure => measure.id === item))
      .filter((measure): measure is MeasureInfo => measure?.scale === scale);
    const span = items.find(measure => measure.available_years)?.available_years;
    const years = span ? `${span[0]}–${span[1]}` : "local";
    const source = config.variable === "temperature" ? "MERRA-2" : scale === "daily" ? "Final only" : "IMERG";
    return <optgroup label={`${scale === "daily" ? "Daily" : "Monthly"} scale (${years}, ${source})`}>{items.map(option)}</optgroup>;
  };
  // Seasons are named and marked after the window the measure's scale really uses.
  const scale = info?.scale ?? "daily";
  const half = seasonHalf(config.season, scale);
  const active = config.season ? seasonMonths(config.season, scale) : config.months;

  return (
    <section className={`measures${step ? " panel-step" : ""}`} aria-label={`Panel ${id}: more statistical analyses`}>
      {step ? <h3 className="step-title"><span className="step-number" aria-hidden="true">{step}</span>More statistical analyses · {VARIABLE_LABELS[config.variable]}</h3>
        : <h3>{VARIABLE_LABELS[config.variable]} · panel {id}</h3>}
      <p className="step-intro">The time series describes the dates you chose. These are <strong>other analyses</strong> that answer one
        specific question each ({config.variable === "temperature"
          ? "mean temperature, anomalies, hot months, hot days, warm nights, heat waves, extremes, long-term trends"
          : "how much it rains in a season, whether a year was normal, droughts, dry days in a row, heavy rain, long-term trends"})
        {" "}with tests designed for {config.variable === "temperature" ? "temperature" : "rainfall"}. They use the same place but their own months and years.</p>
      <p className="muted">Each answer shows its uncertainty, the test used and a confidence level set by how many complete years support it.
        They always use the bundled local NASA files, whatever the data source chosen above: IMERG precipitation (monthly 1998→, daily Final 2014→)
        and MERRA-2 temperature (monthly 1998→, daily 2014→, 0.5° × 0.625° grid).</p>
      {catalogError && <p className="error" role="alert">{catalogError}</p>}
      <form onSubmit={submit}>
        <label>Question
          <select value={config.measure} disabled={!catalog} onChange={event => onChange({ ...config, measure: event.target.value, yearStart: null, yearEnd: null })}>
            {catalog ? <>{group("daily")}{group("monthly")}</> : <option>Loading…</option>}
          </select>
        </label>
        {info && <p className="muted">{info.question}</p>}
        <label>Months / season
          <select value={config.preset} disabled={monthsDisabled} onChange={event => onChange(applyPreset(config, event.target.value))}>
            {MONTH_PRESETS.map(item => <option key={item.value} value={item.value}>{presetLabel(item.value, item.label, scale)}</option>)}
          </select>
        </label>
        <div className="month-chips" role="group" aria-label="Months included" aria-disabled={monthsDisabled}>
          {MONTHS.map((label, index) => {
            const month = index + 1;
            const partial = half[month];
            return <button type="button" key={label} disabled={monthsDisabled}
              className={`month-chip${active.includes(month) ? " on" : ""}${partial ? ` half ${partial}` : ""}`}
              aria-pressed={active.includes(month)} title={partial ? (partial === "start" ? "From the 15th/16th" : "Until the 14th/15th") : undefined}
              onClick={() => onChange(toggleMonth(config, month, scale))}>{label}</button>;
          })}
        </div>
        {monthsDisabled && <p className="muted">This measure uses the full monthly series.</p>}
        <div className="fields">
          <label>From year
            <YearField listId={`years-${id}`} value={years?.[0] ?? null} span={span} onCommit={start =>
              onChange({ ...config, yearStart: start, yearEnd: years && years[1] < start ? start : config.yearEnd })} /></label>
          <label>To year
            <YearField listId={`years-${id}`} value={years?.[1] ?? null} span={span} onCommit={end =>
              onChange({ ...config, yearEnd: end, yearStart: years && years[0] > end ? end : config.yearStart })} /></label>
          <datalist id={`years-${id}`}>{yearOptions.map(year => <option key={year} value={year} />)}</datalist>
        </div>
        {config.measure === "wet_days" && <label>Threshold
          <select value={config.threshold} onChange={event => onChange({ ...config, threshold: Number(event.target.value) })}>
            <option value={1}>≥ 1 mm (rain)</option><option value={10}>≥ 10 mm (heavy)</option><option value={20}>≥ 20 mm (very heavy)</option>
          </select></label>}
        {config.measure === "dry_spell" && <label>Days in a row
          <input type="number" min={2} max={60} value={config.days} onChange={event => onChange({ ...config, days: event.target.valueAsNumber || 7 })} /></label>}
        {THRESHOLD_MEASURES.includes(config.measure) && <div className="fields">
          <label>Hot day rule
            <select value={config.tempThreshold === null ? "percentile" : "fixed"}
              onChange={event => onChange({ ...config, tempThreshold: event.target.value === "fixed"
                ? (config.measure === "warm_nights" ? 20 : 35) : null })}>
              <option value="percentile">Above the usual for that date (percentile)</option>
              <option value="fixed">Above a fixed temperature</option>
            </select></label>
          {config.tempThreshold === null
            ? <label>Percentile<select value={config.percentile} onChange={event => onChange({ ...config, percentile: Number(event.target.value) })}>
                {[90, 95, 99].map(value => <option key={value} value={value}>{value}th</option>)}</select></label>
            : <label>Threshold (°C)<input type="number" step={0.5} min={-40} max={60} value={config.tempThreshold}
                onChange={event => onChange({ ...config, tempThreshold: Number.isFinite(event.target.valueAsNumber) ? event.target.valueAsNumber : 0 })} /></label>}
        </div>}
        {config.measure === "heat_waves" && <label>Hot days in a row
          <input type="number" min={2} max={15} value={config.minRun} onChange={event => onChange({ ...config, minRun: event.target.valueAsNumber || 3 })} /></label>}
        {config.measure === "drought" && <label>SPI scale
          <select value={config.scale} onChange={event => onChange({ ...config, scale: Number(event.target.value) })}>
            {[1, 3, 6, 12].map(scale => <option key={scale} value={scale}>{scale} month{scale > 1 ? "s" : ""}</option>)}
          </select></label>}
        <button type="submit" disabled={!place || !info?.available || pendingKey === key}>Run analysis {id}</button>
        {!place && <p role="status">Select a place on the map first.</p>}
        {pendingKey === key && <p role="status">Calculating…</p>}
        {error?.key === key && <pre className="error" role="alert">{error.message}</pre>}
      </form>
      {result && <MeasureView result={result} reference={reference?.measure_id === result.measure_id ? reference : null} />}
    </section>
  );
}

function YearField({ listId, value, span, onCommit }: {
  listId: string; value: number | null; span: [number, number] | null | undefined; onCommit: (year: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);   // null = not editing, show the committed value
  const valid = (text: string) => {
    const year = Number(text);
    return /^\d{4}$/.test(text) && span && year >= span[0] && year <= span[1] ? year : null;
  };
  const finish = () => {
    const year = draft === null ? null : valid(draft.trim());
    if (year !== null && year !== value) onCommit(year);
    setDraft(null);
  };
  return <input type="text" inputMode="numeric" maxLength={4} list={listId} disabled={!span}
    placeholder={value !== null ? String(value) : ""}
    value={draft ?? (value ?? "")}
    // Emptying on focus lets the browser show the whole list instead of only the current year.
    onFocus={() => setDraft("")}
    onChange={event => {
      const text = event.target.value.replace(/\D/g, "");
      const year = valid(text);
      if (year !== null) { onCommit(year); setDraft(null); event.target.blur(); } else setDraft(text);
    }}
    onBlur={finish}
    onKeyDown={event => {
      if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
      if (event.key === "Escape") { setDraft(null); event.currentTarget.blur(); }
    }} />;
}

export function MeasureView({ result, reference }: { result: MeasureResult; reference: MeasureResult | null }) {
  const figures = (MAIN_FIGURES[result.measure_id] ?? []).flatMap(([path, label, unit, ciPath]) => {
    const value = valueAt(result, path);
    if (value === null || value === undefined) return [];
    const ci = ciPath ? valueAt(result, ciPath) as [number | null, number | null] | undefined : undefined;
    const delta = reference && !path.includes("error") ? deltaVsA(value, valueAt(reference, path), unit) : null;
    const shown = typeof value === "number"
      ? (path.startsWith("p_") && value < 0.001 ? "< 0.001" : format(value, Math.abs(value) < 1 && value !== 0 ? 3 : 1))
      : String(value);
    return [<div className="stat" key={path}>
      <h3>{fillLabel(label, result)}</h3>
      <p className="rate">{shown} <small>{unit}</small></p>
      {ci && ci[0] !== null && ci[1] !== null && <p className="muted">95% CI {format(ci[0], Math.abs(ci[0]) < 1 ? 2 : 1)}–{format(ci[1], Math.abs(ci[1]) < 1 ? 2 : 1)}</p>}
      {delta && <p className={delta.value >= 0 ? "delta up" : "delta down"}>{delta.value >= 0 ? "+" : ""}{format(delta.value)} {delta.kind} vs A</p>}
    </div>];
  });
  const table = result.by_year ?? result.by_month ?? result.longest_dry_spell_by_year;
  const rows = table ? Object.entries(table).map(([period, row]) =>
    [period, row !== null && typeof row === "object" ? row as Record<string, unknown> : { value: row }] as const) : [];
  const columns = [...new Set(rows.flatMap(([, row]) => Object.keys(row)))];
  const cell = (value: unknown, column: string) => value === null || value === undefined ? "—"
    : typeof value === "boolean" ? (value ? "yes" : "no")
    : typeof value === "number" ? (column.endsWith("_since") ? String(value) : format(value, Number.isInteger(value) ? 0 : 1))
    : String(value);
  const columnLabel = (column: string) => column === "value" && result.measure_id === "dry_spell"
    ? "Longest dry spell (days)" : COLUMN_LABELS[column] ?? column;
  return (
    <section className="measure-result" aria-label="Measure result">
      <h3>{result.measure} · {result.place}</h3>
      <p className="badges">
        {result.months && <span className="chip">{result.months}</span>}
        <span className={`badge confidence-${result.confidence}`} title={result.confidence_note}>confidence: {result.confidence}</span>
        {result.significant !== undefined && <span className="chip">{result.significant ? "statistically significant" : "not significant"} (α = 0.05)</span>}
      </p>
      <p className="muted">{result.confidence_note} Complete years: <strong>{result.n_years}</strong>.
        {result.ci_includes_interannual_variability === false && " The CI only reflects variation within the observed years, not between years: it is optimistic."}
        {" "}Product: {result.product}.{result.data_until ? ` Data until ${result.data_until}.` : ""}</p>
      {figures.length > 0 && <div className="statistics">{figures}</div>}
      {result.reading && <p className="note">{result.reading}</p>}
      {result.caveat && <p className="note">⚠ {result.caveat}</p>}
      {result.resolution?.warning && <p className="note">⚠ Resolution: {result.resolution.warning}</p>}
      {rows.length > 0 && <div className="table-scroll">
        <table aria-label="Measure details">
          <thead><tr><th>{result.by_month ? "Month" : "Year"}</th>{columns.map(column => <th key={column}>{columnLabel(column)}</th>)}</tr></thead>
          <tbody>{rows.map(([period, row]) => <tr key={period}><td>{period}</td>
            {columns.map(column => <td key={column}>{cell(row[column], column)}</td>)}</tr>)}</tbody>
        </table>
      </div>}
      <details><summary>Method</summary><p>{result.method}</p></details>
    </section>
  );
}
