"use client";

import { Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ChatChart as ChartData } from "@/lib/chat-charts";
import styles from "./ChatbotWidget.module.css";
import { HEAT_COLOR, RAIN_COLOR } from "./TrendChart";

export default function ChatChart({ chart }: { chart: ChartData }) {
  const color = chart.variable === "temperature" ? HEAT_COLOR : RAIN_COLOR;
  return <figure className={styles.chartFigure}>
    <figcaption className={styles.chartTitle}>{chart.title} <span>{chart.units}</span></figcaption>
    <div className={styles.nativeChart} role="img" aria-label={`${chart.title}, ${chart.units}, ${chart.period}`}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 350, height: 220 }}>
        <ComposedChart data={chart.points} margin={{ top: 12, right: 12, bottom: 8, left: 0 }}>
          <CartesianGrid stroke="#e3eaf0" vertical={false} />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} minTickGap={30} tickLine={false} />
          <YAxis width={48} tick={{ fontSize: 10 }} domain={chart.kind === "bar" ? [0, "auto"] : ["auto", "auto"]} />
          <Tooltip formatter={(value) => [String(value), chart.units]} />
          {chart.kind === "bar"
            ? <Bar dataKey="value" name={chart.units} fill={color} maxBarSize={30} isAnimationActive={false} />
            : <Line dataKey="value" name={chart.units} stroke={color} type="linear" strokeWidth={2}
              connectNulls={false} dot={chart.points.length <= 36 ? { r: 3 } : false} isAnimationActive={false} />}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
    <div className={styles.chartMeta}>
      <p>{chart.location}</p><p>{chart.period}</p><p>{chart.product}</p>
      <p>{chart.source} · {chart.points.length} periods. Missing observations remain gaps.</p>
    </div>
    {chart.warnings.length > 0 && <ul className={styles.chartWarnings}>
      {chart.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
    </ul>}
    <details className={styles.chartData}><summary>View backend data</summary>
      <div className={styles.chartDataScroll}><table>
        <caption>{chart.title} ({chart.units})</caption>
        <thead><tr><th>Period</th><th>{chart.units}</th><th>Quality</th></tr></thead>
        <tbody>{chart.points.map(point => <tr key={point.label}>
          <td>{point.label}</td><td>{point.value === null ? "Missing" : point.value}</td>
          <td>{point.quality ?? "Backend monthly mean"}</td>
        </tr>)}</tbody>
      </table></div>
      <p className={styles.chartMeta}>Retrieved {chart.retrievedAt}</p>
    </details>
  </figure>;
}
