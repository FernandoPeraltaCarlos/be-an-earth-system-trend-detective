"use client";

import { useEffect, useState } from "react";
import { Area, Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { loadClimograph } from "@/lib/api";
import { MONTHS } from "@/lib/measures";
import type { ClimographMonth, ClimographResponse, Location } from "@/lib/trend-types";
import { HEAT_COLOR, RAIN_COLOR } from "./TrendChart";

type Props = { place: Location | null; start: string; end: string };
const message = (error: unknown) => error instanceof Error ? error.message : "The request failed. Please retry.";

function MonthTooltip({ active, payload }: { active?: boolean; payload?: { payload: ClimographMonth }[] }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  return <div className="chart-tooltip"><strong>{MONTHS[row.month - 1]}</strong>
    <p>Temperature {row.temperature_c.toFixed(1)} °C (range {row.temperature_min_c.toFixed(1)}–{row.temperature_max_c.toFixed(1)})</p>
    <p>Rain {row.precipitation_mm.toFixed(0)} mm</p>
    <p className="muted">{row.years} year{row.years === 1 ? "" : "s"}</p></div>;
}

/**
 * Climograph for the joint window: temperature (°C) above, rain (mm/month) below, on one month axis.
 * Two charts instead of a dual-axis chart, so each value is read against its own honest scale.
 */
export default function Climograph({ place, start, end }: Props) {
  const key = place && start && end ? JSON.stringify({ place, start, end }) : "";
  const [outcome, setOutcome] = useState<{ key: string; data: ClimographResponse } | null>(null);
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const { place, start, end } = JSON.parse(key);
      void loadClimograph(place, start, end, controller.signal)
        .then(data => { if (!controller.signal.aborted) setOutcome({ key, data }); })
        .catch(error => { if (!controller.signal.aborted) setFailure({ key, message: message(error) }); });
    }, 400);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [key]);

  if (!key) return null;
  const data = outcome?.key === key ? outcome.data : null;
  const error = failure?.key === key ? failure.message : "";
  const rows = data?.months?.map(row => ({ ...row, label: MONTHS[row.month - 1] })) ?? [];
  // Round 5 °C steps that contain the coolest-to-warmest band.
  const low = rows.length ? Math.floor((Math.min(...rows.map(row => row.temperature_min_c)) - 0.5) / 5) * 5 : 0;
  const high = rows.length ? Math.ceil((Math.max(...rows.map(row => row.temperature_max_c)) + 0.5) / 5) * 5 : 30;
  const ticks = Array.from({ length: (high - low) / 5 + 1 }, (_, index) => low + 5 * index);
  // Same band scale in both charts, so each month's point sits right above its bar.
  const axis = { dataKey: "label", tickLine: false, interval: 0 as const, scale: "band" as const };
  return (
    <section className="climograph" aria-label="Climograph">
      <h3>Climograph · {data?.place ?? "selected place"}</h3>
      {!data && !error && <p role="status">Building the climograph…</p>}
      {error && <pre className="error" role="alert">{error}</pre>}
      {data && !data.enough && <p className="note">{data.message}</p>}
      {data?.enough && <>
        <p className="muted">Monthly means over {data.years} year{data.years === 1 ? "" : "s"} ({data.span}) ·
          {" "}{data.annual_temperature_c} °C on average · {data.annual_precipitation_mm} mm per year ·
          {" "}wettest {MONTHS[(data.wettest_month ?? 1) - 1]}, warmest {MONTHS[(data.warmest_month ?? 1) - 1]}. {data.note}</p>
        <p className="chart-title">Temperature (°C) · line = mean, band = coolest to warmest year</p>
        <div className="chart climograph-chart" role="img" aria-label="Mean monthly temperature">
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 4 }} syncId="climograph">
              <CartesianGrid stroke="#e3eaf0" vertical={false} />
              <XAxis {...axis} tick={false} height={4} />
              <YAxis width={44} unit="°" domain={[low, high]} ticks={ticks} />
              <Tooltip content={<MonthTooltip />} />
              <Area dataKey={(row: ClimographMonth) => [row.temperature_min_c, row.temperature_max_c]} stroke="none"
                fill={HEAT_COLOR} fillOpacity={0.14} isAnimationActive={false} activeDot={false} />
              <Line dataKey="temperature_c" stroke={HEAT_COLOR} strokeWidth={2} isAnimationActive={false}
                dot={{ r: 4, strokeWidth: 2, stroke: "#ffffff", fill: HEAT_COLOR }} activeDot={{ r: 6 }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <p className="chart-title">Rain (mm per month)</p>
        <div className="chart climograph-chart" role="img" aria-label="Mean monthly rain">
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 4, left: 4 }} syncId="climograph">
              <CartesianGrid stroke="#e3eaf0" vertical={false} />
              <XAxis {...axis} />
              <YAxis width={44} tickFormatter={value => Number(value).toFixed(0)} />
              <Tooltip content={<MonthTooltip />} cursor={{ fill: "#0d4aa314" }} />
              <Bar dataKey="precipitation_mm" fill={RAIN_COLOR} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <details>
          <summary>Climograph values</summary>
          <div className="table-scroll"><table aria-label="Climograph values">
            <thead><tr><th>Month</th><th>Mean temperature (°C)</th><th>Range (°C)</th><th>Rain (mm)</th><th>Years</th></tr></thead>
            <tbody>{rows.map(row => <tr key={row.month}><td>{row.label}</td><td>{row.temperature_c.toFixed(1)}</td>
              <td>{row.temperature_min_c.toFixed(1)}–{row.temperature_max_c.toFixed(1)}</td>
              <td>{row.precipitation_mm.toFixed(0)}</td><td>{row.years}</td></tr>)}</tbody>
          </table></div>
        </details>
        <p className="muted">{data.products}. Uses the monthly products whatever data source each panel shows.</p>
      </>}
    </section>
  );
}
