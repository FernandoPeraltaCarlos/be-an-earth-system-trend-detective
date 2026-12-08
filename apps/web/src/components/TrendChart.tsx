"use client";

import { useId } from "react";
import { Bar, CartesianGrid, Cell, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Frequency, SeriesValue } from "@/lib/trend-types";

const LABELS: Record<Frequency, string> = {
  daily: "Daily precipitation (mm)", weekly: "Weekly accumulation (mm)",
  monthly: "Monthly accumulation (mm)", annual: "Annual accumulation (mm)",
};
const TEMPERATURE_LABELS: Record<Frequency, string> = {
  daily: "Daily mean temperature (°C)", weekly: "Weekly mean temperature (°C)",
  monthly: "Monthly mean temperature (°C)", annual: "Annual mean temperature (°C)",
};
export const RAIN_COLOR = "#0d4aa3";
export const HEAT_COLOR = "#dd361c";

type Props = { series: SeriesValue[]; anomalies: boolean; frequency: Frequency; domain?: [number, number]; units?: string };

export default function TrendChart({ series, anomalies, frequency, domain, units = "mm" }: Props) {
  const patternId = `late-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const temperature = units === "°C";
  // Temperature is a level, not an accumulation: always a line.
  const lines = temperature || frequency === "daily" || frequency === "weekly";
  const color = temperature ? HEAT_COLOR : RAIN_COLOR;
  // Lines: Final and Late are separate series so preliminary values are drawn dashed; gaps stay empty.
  const data = series.map(row => ({
    ...row, time: Date.parse(`${row.date}T00:00:00Z`),
    final_value: row.late_days ? null : row.value,
    late_value: row.late_days ? row.value : null,
  }));
  const label = anomalies ? `Monthly anomaly (${units})` : (temperature ? TEMPERATURE_LABELS : LABELS)[frequency];
  return (
    <div className="chart" role="img" aria-label={`${temperature ? "Temperature" : "Precipitation"} time series`}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <ComposedChart data={data} margin={{ top: 12, right: 20, bottom: 8, left: 4 }}>
          <defs>
            <pattern id={patternId} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" fill="#f6dfaa" /><line x1="0" y1="0" x2="0" y2="6" stroke="#926114" strokeWidth="2" />
            </pattern>
          </defs>
          <CartesianGrid stroke="#d8e3eb" strokeDasharray="3 3" />
          <XAxis dataKey="time" type="number" scale="time" domain={["dataMin", "dataMax"]}
            tickFormatter={time => new Date(time).toISOString().slice(0, frequency === "annual" ? 4 : 7)} minTickGap={35} />
          <YAxis width={48} domain={domain ?? ["auto", "auto"]} />
          <Tooltip content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const row = payload[0].payload as SeriesValue;
            return <div className="chart-tooltip"><strong>{row.date}</strong>
              <p>{row.value === null ? "Missing or incomplete" : `${row.value.toFixed(frequency === "daily" || temperature ? 2 : 1)} ${units}`} ({row.quality})</p>
              {!temperature && <><p>Final: {row.final_days} days; Late: {row.late_days} days</p>
              <p>{row.late_days ? "Excluded from trend and seasonal baseline" : "Final-only analysis"}</p></>}
            </div>;
          }} />
          <Legend />
          {lines ? <>
            <Line dataKey="final_value" name={temperature ? label : `${label} · Final`} stroke={color}
              strokeWidth={temperature && frequency !== "daily" ? 2 : 1.2} dot={false} connectNulls={false} isAnimationActive={false} />
            {!temperature && <Line dataKey="late_value" name="Preliminary (IMERG Late)" stroke="#926114" strokeWidth={1.2}
              strokeDasharray="4 3" dot={false} connectNulls={false} isAnimationActive={false} />}
          </> : (
            <Bar dataKey="value" name={label} fill="#0d4aa3" isAnimationActive={false}>
              {data.map(row => <Cell key={row.date} fill={row.late_days > 0 ? `url(#${patternId})` : "#0d4aa3"} />)}
            </Bar>
          )}
          <Line dataKey="trend_value" name="OLS fit" stroke={color} strokeWidth={2}
            strokeDasharray="5 4" connectNulls={false} isAnimationActive={false} dot={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
