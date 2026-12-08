"use client";

import { useEffect, useState } from "react";
import { loadRegions } from "@/lib/api";
import type { PanelConfig } from "@/lib/comparison";
import { canMapSelection } from "@/lib/map-selection";
import { hasSeasonalCoverage } from "@/lib/seasonality";
import type { DatasetInfo, Frequency, RegionsCatalog } from "@/lib/trend-types";
import PlaceControls from "./PlaceControls";

type Props = {
  config: PanelConfig;                 // panel A: leads place and time in joint mode
  onChange: (patch: Partial<PanelConfig>) => void;
  window: { start: string; end: string };
  infos: (DatasetInfo | null)[];
  frequencies: Frequency[];
  mapDates: { start: string; end: string };
  onMapDates: (dates: { start: string; end: string }) => void;
  onAnalyze: () => void;
  mixed: boolean;
};
const LABELS: Record<Frequency, string> = { daily: "Daily", weekly: "Weekly", monthly: "Monthly", annual: "Annual" };

/** Joint A | B parameters: one place, one analysis window and one map period for both panels. */
export default function SharedParameters({ config, onChange, window, infos, frequencies, mapDates, onMapDates, onAnalyze, mixed }: Props) {
  const [regions, setRegions] = useState<RegionsCatalog | null>(null);
  const [regionsError, setRegionsError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void loadRegions("local", controller.signal).then(data => { if (!controller.signal.aborted) setRegions(data); })
      .catch(error => { if (!controller.signal.aborted) setRegionsError(error instanceof Error ? error.message : "Regions unavailable."); });
    return () => controller.abort();
  }, []);
  const ready = infos.every(Boolean);
  const min = ready ? infos.map(info => info!.start_date).sort().at(-1) : undefined;
  const max = ready ? infos.map(info => info!.final_end || info!.end_date).sort()[0] : undefined;
  const seasonalAllowed = config.frequency === "monthly" && ready
    && infos.every(info => hasSeasonalCoverage(info, window.start, window.end));
  return (
    <section className="shared-parameters" aria-label="Shared parameters">
      <h2 className="section-title step-title"><span className="step-number" aria-hidden="true">1</span>Place and dates <small>shared by both panels</small></h2>
      <div className="parameter-grid">
        <fieldset>
          <legend>Place</legend>
          <PlaceControls config={config} onChange={onChange} regions={regions} regionsError={regionsError} />
        </fieldset>
        <fieldset>
          <legend>Series dates</legend>
          <div className="fields">
            <label>Series from<input type="date" min={min} max={max} value={window.start} onChange={event => onChange({ start: event.target.value })} /></label>
            <label>Series to<input type="date" min={min} max={max} value={window.end} onChange={event => onChange({ end: event.target.value })} /></label>
          </div>
          <div className="fields">
            <label>Values shown<select value={frequencies.includes(config.frequency) ? config.frequency : "monthly"}
              onChange={event => onChange({ frequency: event.target.value as Frequency, seasonal: false })}>
              {frequencies.map(frequency => <option key={frequency} value={frequency}>{LABELS[frequency]}</option>)}
            </select></label>
            <label className="checkbox"><input type="checkbox" disabled={!seasonalAllowed} checked={seasonalAllowed && config.seasonal}
              onChange={event => onChange({ seasonal: event.target.checked })} />Remove monthly seasonality</label>
          </div>
          <p className="muted">{min && max ? `Both data sources cover ${min} to ${max}.` : "Loading data coverage…"}
            {mixed ? " The climograph and heat–rain links use this window too." : ""}</p>
          <p className="map-dates-title"><strong>Map colors</strong> <span className="scope-tag">map only</span></p>
          <div className="fields">
            <label>Map period from<input type="date" value={mapDates.start} onChange={event => onMapDates({ start: event.target.value, end: mapDates.end || event.target.value })} /></label>
            <label>Map period to<input type="date" value={mapDates.end} onChange={event => onMapDates({ end: event.target.value, start: mapDates.start || event.target.value })} /></label>
          </div>
          <button type="button" onClick={onAnalyze} disabled={!ready || !canMapSelection(config.location) || !window.start || !window.end}>
            Analyze A and B</button>
          <p className="muted">The map period only changes the colors on both maps; it does not filter the series.</p>
        </fieldset>
      </div>
    </section>
  );
}
