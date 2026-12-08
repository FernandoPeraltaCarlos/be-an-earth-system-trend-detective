"use client";

import { useEffect, useState } from "react";
import { runInsights } from "@/lib/api";
import { describeAdjustment, insightRequest, monthList, type MeasureConfig } from "@/lib/measures";
import type { InsightResponse, Location } from "@/lib/trend-types";
import { MeasureView } from "./MeasuresPanel";

type Props = {
  configA: MeasureConfig;
  placeA: Location | null;
  configB: MeasureConfig;
  placeB: Location | null;
};

const message = (error: unknown) => error instanceof Error ? error.message : "The request failed. Please retry.";

/** Temperature × precipitation links between A and B: shown only when relevant and significant. */
export default function InsightsPanel({ configA, placeA, configB, placeB }: Props) {
  const body = insightRequest(configA, placeA, configB, placeB);
  const key = body ? JSON.stringify(body) : "";
  const [outcome, setOutcome] = useState<{ key: string; data: InsightResponse } | null>(null);
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);

  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    // Wait for the settings to settle so editing months or years doesn't fire a request per click.
    const timer = window.setTimeout(() => {
      void runInsights(JSON.parse(key), controller.signal)
        .then(data => { if (!controller.signal.aborted) setOutcome({ key, data }); })
        .catch(error => { if (!controller.signal.aborted) setFailure({ key, message: message(error) }); });
    }, 600);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [key]);

  if (!body) return null;
  const data = outcome?.key === key ? outcome.data : null;
  const error = failure?.key === key ? failure.message : "";
  const shown = data?.insights.filter(item => item.shown) ?? [];
  const checked = data?.insights.filter(item => !item.shown) ?? [];
  const months = data?.months ? monthList(data.months) : "";
  const aligned = data?.align === "a";
  const rainPanel = data?.temperature_panel === "A" ? "B" : "A";

  return (
    <section className="insights" aria-label="Temperature and precipitation insights">
      <h3>Heat–rain links</h3>
      {data?.applicable && <p className="muted">
        Temperature from panel {data.temperature_panel}, rain from panel {rainPanel}
        {data.same_place ? " (same place)" : " (different places)"} · {aligned ? "panel A's months" : "months both panels share"}: {months}
        {data.period ? ` · ${data.period[0]}–${data.period[1]}` : aligned ? " · all years" : " · all shared years"}.
        Links appear only when they apply, have enough years to be tested and are statistically significant (α = 0.05).
      </p>}
      {data?.applicable && (data.adjustments?.length ?? 0) > 0 && <p className="muted">
        Data adjusted from panel A for meaningful insights ({data.adjustments!.map(describeAdjustment).join("; ")}); panel B&rsquo;s own measures are unchanged.
      </p>}
      {!data && !error && <p role="status">Looking for temperature–rain links…</p>}
      {error && <pre className="error" role="alert">{error}</pre>}
      {data && shown.length === 0 && <p className="note">No significant temperature–rain link in this window. That does not prove there is
        none: try the rainy season, a longer period or a larger area.</p>}
      {shown.map(item => <article className="insight" key={item.measure_id}>
        <h3>{item.name}</h3>
        <p className="insight-headline">{item.reason}</p>
        {item.result && <details>
          <summary>Figures, test and method</summary>
          <MeasureView result={item.result} reference={null} />
        </details>}
      </article>)}
      {checked.length > 0 && <details className="insights-checked">
        <summary>Also checked ({checked.length})</summary>
        <ul>{checked.map(item => <li key={item.measure_id}><strong>{item.name}:</strong> {item.reason}</li>)}</ul>
      </details>}
    </section>
  );
}
