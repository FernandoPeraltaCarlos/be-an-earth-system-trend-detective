"use client";

import { useCallback, useMemo, useState } from "react";
import {
  DEFAULT_PROVIDER, copyPanel, defaultPanel, defaultTools, followPlace, jointConfig, jointWindow, percentChange,
  percentComparable, resultForConfig, sharedDomain, sharedFrequencies, sharedRange,
  type PanelAnalysis, type PanelConfig, type PanelTools,
} from "@/lib/comparison";
import type { MapView } from "@/lib/map-selection";
import { setVariable } from "@/lib/measures";
import { isTemperatureMap } from "@/lib/raster";
import type { MapRaster, Variable } from "@/lib/trend-types";
import Climograph from "./Climograph";
import InsightsPanel from "./InsightsPanel";
import type { MeasureOutcome } from "./MeasuresPanel";
import SharedParameters from "./SharedParameters";
import TrendPanel, { type PanelPart } from "./TrendPanel";
import { useDataset } from "./useDataset";
import VariableToggle from "./VariableToggle";

export default function TrendForm() {
  const [a, setA] = useState(defaultPanel);
  const [b, setB] = useState(defaultPanel);
  const [toolsA, setToolsA] = useState(defaultTools);
  const [toolsB, setToolsB] = useState(defaultTools);
  const [analysisA, setResultA] = useState<PanelAnalysis | null>(null);
  const [analysisB, setResultB] = useState<PanelAnalysis | null>(null);
  const [measureA, setMeasureA] = useState<MeasureOutcome | null>(null);
  const [measureB, setMeasureB] = useState<MeasureOutcome | null>(null);
  const [rasterA, setRasterA] = useState<MapRaster | null>(null);
  const [rasterB, setRasterB] = useState<MapRaster | null>(null);
  const [compare, setCompare] = useState(false);
  // Joint (default): shared parameters on top, maps side by side, joint analysis, then series and measures.
  // Independent: each panel has its own place and parameters, as two separate analyses.
  const [joint, setJoint] = useState(true);
  const [sync, setSync] = useState(true);
  const [sharedScale, setSharedScale] = useState(true);
  const [runToken, setRunToken] = useState(0);
  const [view, setView] = useState<MapView>({ latitude: 23.5, longitude: -102, zoom: 5 });
  const following = compare && joint;
  const infoA = useDataset(a.provider);
  const infoB = useDataset(b.provider);
  // Memoized so results survive re-renders and clear only when the shared place/time (or the panel) changes.
  const window = useMemo(() => jointWindow(a, infoA, infoB), [a, infoA, infoB]);
  const frequencies = useMemo(() => sharedFrequencies(a.provider, b.provider), [a.provider, b.provider]);
  const aShown = useMemo(() => following ? jointConfig(a, a, window, frequencies) : a, [following, a, window, frequencies]);
  const bShown = useMemo(() => following ? jointConfig(b, a, window, frequencies) : b, [following, b, a, window, frequencies]);
  const resultA = resultForConfig(analysisA, aShown);
  const resultB = resultForConfig(analysisB, bShown);
  const changeA = useCallback((patch: Partial<PanelConfig>) => {
    setA(config => ({ ...config, ...patch })); setResultA(null);
  }, []);
  const changeB = useCallback((patch: Partial<PanelConfig>) => {
    setB(config => ({ ...config, ...patch })); setResultB(null);
  }, []);
  const changeToolsA = useCallback((patch: Partial<PanelTools>) => setToolsA(tools => ({ ...tools, ...patch })), []);
  const changeToolsB = useCallback((patch: Partial<PanelTools>) => setToolsB(tools => ({ ...tools, ...patch })), []);
  const domain = resultA && resultB && compare ? sharedDomain(resultA, resultB) : undefined;
  const comparable = resultA && resultB && percentComparable(resultA, resultB);
  const delta = comparable ? percentChange(resultA.descriptive.total_mm, resultB.descriptive.total_mm) : null;
  const variableA = toolsA.measure.variable;
  const variableB = toolsB.measure.variable;
  const range = compare && sharedScale && toolsA.raster.show && toolsB.raster.show ? sharedRange(rasterA, rasterB) : null;
  const mixed = compare && variableA !== variableB;
  // Joint maps share one date range, kept in A. Unset, it is the latest month both layers have: temperature's,
  // since daily MERRA-2 ends before the preliminary IMERG days do.
  const temperatureLayer = [rasterA, rasterB].find(raster => raster && isTemperatureMap(raster)) ?? null;
  const mapDates = toolsA.raster.start ? { start: toolsA.raster.start, end: toolsA.raster.end }
    : mixed && temperatureLayer ? { start: temperatureLayer.start_date, end: temperatureLayer.end_date } : { start: "", end: "" };
  const toolsShown = (tools: PanelTools) => following ? { ...tools, raster: { ...tools.raster, ...mapDates } } : tools;

  // A panel switching variable takes that variable's data source and starts its map at its own latest month.
  const variableFor = (setTools: typeof setToolsA, change: typeof changeA) => (variable: Variable) => {
    setTools(tools => ({ ...tools, measure: setVariable(tools.measure, variable), raster: { ...tools.raster, start: "", end: "" } }));
    change({ provider: DEFAULT_PROVIDER[variable], start: "", end: "", seasonal: false });
  };
  function chooseJoint(next: boolean) {
    // Leaving joint mode, B keeps the place and window it was showing, so nothing jumps.
    if (!next) {
      setB(config => ({ ...followPlace(config, a), start: bShown.start, end: bShown.end, frequency: bShown.frequency }));
      setA(config => ({ ...config, start: aShown.start, end: aShown.end, frequency: aShown.frequency }));
      setToolsB(tools => ({ ...tools, raster: { ...tools.raster, ...mapDates } }));
    }
    setJoint(next);
  }
  const pairing = !compare ? null
    : joint ? `Joint analysis: one place and one time window for both panels.${mixed ? " The climograph and heat–rain links appear below the maps." : ""}`
    : "Independent analysis: each panel has its own place and parameters.";

  const panel = (id: "A" | "B", part: PanelPart) => {
    const isA = id === "A";
    const config = isA ? aShown : bShown;
    return <TrendPanel key={`${id}-${part}-${config.provider}`} id={id} part={part} follows={!isA && following ? "A" : undefined}
      config={config} onChange={isA ? changeA : changeB} result={isA ? resultA : resultB} onResult={isA ? setResultA : setResultB}
      domain={domain} view={compare && (sync || following) ? view : null} onView={setView}
      tools={toolsShown(isA ? toolsA : toolsB)} onTools={isA ? changeToolsA : changeToolsB} sharedRange={range}
      onRaster={isA ? setRasterA : setRasterB} measureOutcome={isA ? measureA : measureB}
      onMeasureOutcome={isA ? setMeasureA : setMeasureB} measureReference={isA ? null : measureA?.result ?? null}
      runToken={runToken} />;
  };
  const summary = compare && resultA && resultB && variableA === variableB && variableA === "precipitation" && (
    <section className="comparison-summary" aria-label="Comparison summary">
      <h2>A | B comparison</h2>
      <p>{domain ? "Both charts use the same vertical scale." : "Different frequencies or anomaly modes: chart scales are independent."}</p>
      <p>{delta !== null ? `Raw accumulated precipitation: B is ${delta >= 0 ? "+" : ""}${delta.toFixed(1)}% relative to A.`
        : "Percentage unavailable: use identical providers, products, periods, frequency and full coverage; A must have a positive total."}</p>
      <p className="muted">Totals describe complete raw precipitation periods, not anomalies or climate-change attribution. In the measures, quantities (mm, days) are compared in relative % and probabilities in percentage points (pp).</p>
    </section>
  );

  return (
    <>
      <section className="variable-bar" aria-label="What to analyze">
        <h2>What do you want to analyze?</h2>
        <div className={compare ? "variable-columns" : "variable-single"}>
          <div className={`theme-${variableA}`}><p className="variable-panel">{compare ? "Panel A" : "Analysis"}</p>
            <VariableToggle id="A" value={variableA} onChange={variableFor(setToolsA, changeA)} /></div>
          {compare && <div className={`theme-${variableB}`}><p className="variable-panel">Panel B</p>
            <VariableToggle id="B" value={variableB} onChange={variableFor(setToolsB, changeB)} /></div>}
        </div>
        {pairing && <p className="muted">{pairing}</p>}
      </section>
      <section className="workbench-controls" aria-label="Comparison controls">
        <label className="checkbox"><input type="checkbox" checked={compare} onChange={event => setCompare(event.target.checked)} />Compare A | B</label>
        {compare && <>
          <label className="checkbox"><input type="checkbox" role="switch" checked={!joint}
            onChange={event => chooseJoint(!event.target.checked)} />Independent analysis</label>
          {!joint && <label className="checkbox"><input type="checkbox" checked={sync} onChange={event => setSync(event.target.checked)} />Synchronize maps</label>}
          {variableA === variableB && <label className="checkbox"><input type="checkbox" checked={sharedScale} onChange={event => setSharedScale(event.target.checked)} />Shared map color scale</label>}
          {!joint && <button type="button" className="secondary" onClick={() => {
            setB(copyPanel(a)); setToolsB(structuredClone(toolsA)); setResultB(null); setMeasureB(null);
          }}>Copy A → B</button>}
        </>}
      </section>
      <p className="muted workflow">{following
        ? <>Joint analysis, from top to bottom: <strong>1</strong> shared place and dates · <strong>2</strong> maps ·
          {" "}<strong>3</strong> time series · <strong>4</strong> more statistical analyses.</>
        : <>Work each panel from top to bottom: <strong>1</strong> data source · <strong>2</strong> place and map colors ·
          {" "}<strong>3</strong> time series of that place · <strong>4</strong> more statistical analyses.</>}
        {!compare && <> Turn on <strong>Compare A | B</strong> to relate temperature and rain in one place, or to put two places, two periods or two data sources side by side.</>}</p>
      {compare && <details className="compare-guide" open>
        <summary>How to compare A | B</summary>
        <p><strong>Joint analysis (default)</strong> — one place and one time window for both panels:</p>
        <ol>
          <li><strong>Shared place and dates (1):</strong> choose a point, a shape or a state/municipality, the series dates and, if you want, the map period. Both panels use them.</li>
          <li><strong>Maps (2):</strong> pick each panel&rsquo;s data source and map colors. Panel B follows A&rsquo;s selection.
            {" "}With temperature in one panel and precipitation in the other, the climograph and the heat–rain links appear below the maps (links only when statistically significant).</li>
          <li><strong>Time series (3):</strong> press <em>Analyze A and B</em> and read both series side by side.</li>
          <li><strong>More statistical analyses (4):</strong> each panel runs its own questions; the place stays shared.</li>
        </ol>
        <p><strong>Independent analysis</strong> — each panel has its own place and parameters: set up A following its steps, press <em>Copy A → B</em>,
          then change one thing in B (the place, the period or the data source) and press <em>Get time series B</em>, so any difference comes from that change.
          {" "}<em>Synchronize maps</em> moves both maps together.</p>
        <p><strong>Differences B vs A:</strong> with the same variable, run the same analysis in A and B: panel B shows its difference from A in % for amounts (mm, days),
          in percentage points (pp) for probabilities and in °C for temperatures. <em>Shared map color scale</em> gives the same shade the same value in both maps.</p>
        <p className="muted">Example: CDMX vs Monterrey in the same years (change the place), or CDMX 1998–2010 vs 2011–2024 with the monthly source (change the period).</p>
      </details>}
      {following ? <>
        <div className={`theme-${variableA} shared-theme`}>
        <SharedParameters config={aShown} onChange={changeA} window={window} infos={[infoA, infoB]} frequencies={frequencies}
          mapDates={mapDates} onMapDates={dates => setToolsA(tools => ({ ...tools, raster: { ...tools.raster, ...dates } }))}
          onAnalyze={() => setRunToken(token => token + 1)} mixed={mixed} />
        </div>
        <h2 className="section-title step-title"><span className="step-number" aria-hidden="true">2</span>Maps <small>data source and map colors per panel</small></h2>
        <div className="comparison-panels">{panel("A", "map")}{panel("B", "map")}</div>
        {mixed && <section className="joint-analysis" aria-label="Joint analysis">
          <h2 className="section-title">Joint analysis <small>temperature × precipitation</small></h2>
          <Climograph place={aShown.location} start={window.start} end={window.end} />
          <InsightsPanel configA={toolsA.measure} placeA={aShown.location} configB={toolsB.measure} placeB={bShown.location} />
        </section>}
        <h2 className="section-title step-title"><span className="step-number" aria-hidden="true">3</span>Time series <small>of the shared place, for the series dates</small></h2>
        {summary}
        <div className="comparison-panels">{panel("A", "series")}{panel("B", "series")}</div>
        <h2 className="section-title step-title"><span className="step-number" aria-hidden="true">4</span>More statistical analyses <small>other questions, with tests suited to each variable</small></h2>
        <div className="comparison-panels">{panel("A", "measures")}{panel("B", "measures")}</div>
      </> : <>
        {summary}
        <div className={compare ? "comparison-panels" : "single-panel"}>{panel("A", "all")}{compare && panel("B", "all")}</div>
      </>}
    </>
  );
}
