"use client";

import type { PanelConfig } from "@/lib/comparison";
import type { Location, RegionsCatalog } from "@/lib/trend-types";
import SelectionTools from "./SelectionTools";

type Props = {
  config: PanelConfig;
  onChange: (patch: Partial<PanelConfig>) => void;
  regions: RegionsCatalog | null;
  regionsError: string;
};

/** Place selection: tool (point, rectangle, polygon, state/municipality), INEGI menus and exact coordinates. */
export default function PlaceControls({ config, onChange, regions, regionsError }: Props) {
  const location = config.location;
  const regionCode = location?.type === "region" ? location.code : "";
  const stateCode = regionCode === "00" ? "" : regionCode.slice(0, 2);
  const select = (next: Location | null) => onChange({ location: next, ...(next?.type === "region"
    ? { municipalityLayer: next.code === "00" ? "" : next.code.slice(0, 2) } : {}) });

  function changeMode(mode: PanelConfig["mode"]) {
    if (mode === config.mode) return;
    const next: Location | null = mode === "point" ? { type: "point", latitude: 19.4326, longitude: -99.1332 }
      : mode === "region" ? { type: "region", code: "00" } : null;  // Shapes start empty: drawing begins on the map.
    onChange({ mode, location: next, municipalityLayer: "" });
  }
  function selectRegion(code: string) {
    // Choosing a state or municipality switches to region mode directly.
    onChange({ mode: "region", location: code ? { type: "region", code } : null,
      municipalityLayer: code && code !== "00" ? code.slice(0, 2) : "" });
  }
  return (
    <div className="map-controls">
      <SelectionTools mode={config.mode} onMode={changeMode} />
      <div className="region-menus">
        <label>State<select value={regionCode === "00" ? "00" : stateCode} disabled={!regions}
          onChange={event => selectRegion(event.target.value)}>
          <option value="">{regions ? "Choose a state" : "Loading regions…"}</option><option value="00">All Mexico</option>
          {regions?.states.map(state => <option key={state.code} value={state.code}>{state.name}</option>)}
        </select></label>
        <label>Municipality<select value={regionCode.length === 5 ? regionCode : ""} disabled={!stateCode}
          onChange={event => selectRegion(event.target.value || stateCode)}>
          <option value="">Whole state</option>
          {regions?.states.find(state => state.code === stateCode)?.municipalities.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
        </select></label>
      </div>
      {regionsError && <p className="error" role="alert">{regionsError}</p>}
      {location?.type === "point" && <div className="fields">
        {(["latitude", "longitude"] as const).map(axis => <label key={axis}>{axis}
          <input type="number" step="any" required min={axis === "latitude" ? -90 : -180} max={axis === "latitude" ? 90 : 180}
            value={Number.isFinite(location[axis]) ? location[axis] : ""}
            onChange={event => select({ ...location, [axis]: event.target.valueAsNumber })} />
        </label>)}
      </div>}
      {location?.type === "bbox" && <div className="fields">
        {(["west", "south", "east", "north"] as const).map(axis => <label key={axis}>{axis}
          <input type="number" step="any" required value={Number.isFinite(location[axis]) ? location[axis] : ""}
            onChange={event => select({ ...location, [axis]: event.target.valueAsNumber })} />
        </label>)}
      </div>}
      {config.mode === "region" && regions && <p className="muted">{regions.source}. {regions.method}.</p>}
    </div>
  );
}
