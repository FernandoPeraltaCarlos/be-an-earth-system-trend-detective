import type { MKResult, TrendResponse } from "@/lib/trend-types";
import TrendChart from "./TrendChart";

const number = (value: number) => value.toFixed(3);
const FREQUENCY_LABEL = { daily: "Daily values", weekly: "Weekly accumulations (Monday–Sunday)",
  monthly: "Monthly accumulations", annual: "Annual accumulations" } as const;
const TEMPERATURE_FREQUENCY_LABEL = { daily: "Daily means", weekly: "Weekly means (Monday–Sunday)",
  monthly: "Monthly means", annual: "Annual means" } as const;
const pValue = (value: number) => value < 0.001 ? "< 0.001" : value.toFixed(3);

function MKSummary({ result, label, units }: { result: MKResult; label: string; units: string }) {
  return (
    <div className="stat">
      <h3>{label}</h3>
      <p>p = {pValue(result.p_value)}; tau = {number(result.tau)}</p>
      <p>Sen: {number(result.sen_slope_per_decade)} {units} per decade</p>
      <p>{result.significant ? "Statistically significant in this sample" : "Not statistically significant"}</p>
    </div>
  );
}

export default function TrendResults({ result, domain }: { result: TrendResponse; domain?: [number, number] }) {
  const { meta, trend, descriptive } = result;
  const units = meta.units === "°C" ? "°C" : "mm";
  const temperature = units === "°C";
  const show = (value: number | null | undefined) => value === null || value === undefined ? "Unavailable" : `${value.toFixed(2)} ${units}`;
  return (
    <section aria-label="Analysis results" className="results">
      <h3>{temperature ? "Temperature" : "Precipitation"} over time</h3>
      <p>{(temperature ? TEMPERATURE_FREQUENCY_LABEL : FREQUENCY_LABEL)[meta.frequency]} in {units}
        {meta.remove_seasonality ? " (calendar-month anomalies)" : ""}. {meta.displayed_periods} displayed periods;
        {" "}{meta.n} {temperature ? "" : "Final-only "}periods analyzed;
        {" "}{meta.observed_days} represented days, {meta.missing_days} unrepresented days
        {" "}({(meta.coverage * 100).toFixed(1)}% daily coverage).</p>
      <p className="muted">Provider: {meta.provider}. Product: {meta.product}. Original units: {meta.original_units}. {meta.cached ? "Cached extraction." : "Uncached extraction."}</p>
      <p className="muted">{meta.coverage_basis}</p>
      <p className="muted">{meta.start_date} to {meta.end_date}.
        {meta.n_cells !== null && <> {meta.n_cells} grid cells used.</>}
        {" "}{meta.location.type === "point"
          ? `${meta.provider === "earth_engine" ? "Requested point" : "Nearest cell"}: ${meta.location.latitude.toFixed(3)}, ${meta.location.longitude.toFixed(3)}.`
          : meta.location.type === "bbox"
            ? "Rectangle mean weighted by cosine of latitude; masked cells are excluded."
             : meta.location.type === "polygon" ? `${meta.location.name || "Selected polygon"}: fractional-cell mean weighted by latitude.`
             : `${meta.location.name} (${meta.location.code}), ${meta.location.area_km2.toFixed(1)} km². Method: ${meta.location.method}.`}</p>
      <div className="statistics" aria-label={`Raw ${temperature ? "temperature" : "precipitation"} summary`}>
        {temperature ? <>
          <div className="stat"><h3>Mean</h3><p>{show(descriptive.mean_c)}</p></div>
          <div className="stat"><h3>Coolest period</h3><p>{show(descriptive.min_c)}</p><p>{descriptive.min_date}</p></div>
          <div className="stat"><h3>Warmest period</h3><p>{show(descriptive.max_c)}</p><p>{descriptive.max_date}</p></div>
        </> : <>
          <div className="stat"><h3>Total</h3><p>{show(descriptive.total_mm)}</p></div>
          <div className="stat"><h3>Mean per complete period</h3><p>{show(descriptive.mean_mm)}</p></div>
          <div className="stat"><h3>Maximum</h3><p>{show(descriptive.max_mm)}</p><p>{descriptive.max_date}</p></div>
        </>}
        {descriptive.area_km2 !== null && <div className="stat"><h3>Area</h3><p>{descriptive.area_km2.toFixed(1)} km²</p></div>}
      </div>
      <p className="muted">Summary: {descriptive.complete_periods} complete raw {temperature ? "temperature" : "precipitation"} periods, not anomalies.
        {temperature ? "" : descriptive.includes_preliminary ? " Includes labeled preliminary Late." : " Final data only."}
        {meta.area_basis && ` Area basis: ${meta.area_basis}.`}</p>
      <TrendChart series={result.series} anomalies={meta.remove_seasonality} frequency={meta.frequency} domain={domain} units={units} />
      <p className="muted">{!temperature && meta.preliminary_days > 0 && <>{meta.frequency === "daily" || meta.frequency === "weekly"
        ? "Solid line: Final. Dashed line: periods containing preliminary Late"
        : "Solid bars: Final. Hatched bars: periods containing preliminary Late"} ({meta.preliminary_days} days{meta.late_from ? `, from ${meta.late_from}` : ""}), excluded from trends and seasonal baselines. </>}
        Gaps stay empty. The dashed line is an exploratory {temperature ? "" : "Final-only "}fit, not a forecast or evidence of climate change.</p>
      <h3>Trend of this series</h3>
      <p className="muted">Linear trend and Mann-Kendall tests for the selected dates only. For specific questions with tests suited to {temperature ? "temperature" : "rainfall"}, see the statistical analyses below.</p>
      {trend ? (
        <div className="statistics">
          <div className="stat">
            <h3>Linear trend (OLS)</h3>
            <p className="rate">{number(trend.ols.slope_per_decade)}</p>
            <p>{units} per decade</p>
            <p>95% slope CI: [{trend.ols.confidence_interval_95.map(number).join(", ")}]</p>
            <p>t-test p = {pValue(trend.ols.p_value)}; R² = {number(trend.ols.r_squared)}</p>
            <p>{result.significant ? "Statistically significant in this sample" : "Not statistically significant"} (α = {meta.alpha})</p>
          </div>
          <MKSummary result={trend.mann_kendall} label="Mann-Kendall" units={units} />
          {trend.seasonal_mann_kendall && <MKSummary result={trend.seasonal_mann_kendall} label="Seasonal Mann-Kendall" units={units} />}
        </div>
      ) : <p><strong>Not calculated:</strong> fewer than three observations. No significance conclusion is available.</p>}
      <section className="warnings" aria-label="Data warnings">
        <h3>Read before interpreting</h3>
        <ul>{result.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
      </section>
      <details>
        <summary>Series values</summary>
        <div className="table-scroll">
          <table aria-label="Time series values">
             <thead><tr><th>Period</th><th>{temperature ? "Mean (°C)" : "Raw accumulation (mm)"}</th><th>Displayed ({units})</th><th>Quality</th><th>Final / Late days</th><th>Represented / expected days</th></tr></thead>
            <tbody>{result.series.map(row => (
              <tr key={row.date}><td>{row.date}</td><td>{row.raw_value === null ? "No observations" : number(row.raw_value)}</td>
                <td>{row.value === null ? "No observations" : number(row.value)}</td><td>{row.quality}</td>
                <td>{row.final_days} / {row.late_days}</td><td>{row.valid_days} / {row.expected_days}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </details>
      <details><summary>Raw API response</summary><pre>{JSON.stringify(result, null, 2)}</pre></details>
      <p className="muted">Source: {meta.source}</p>
    </section>
  );
}
