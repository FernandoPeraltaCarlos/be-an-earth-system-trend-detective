export type ChartRequest = { operation: "series" | "climograph"; parameters: Record<string, unknown> };
export type ChatChart = {
  id: string;
  title: string;
  kind: "line" | "bar";
  variable: "precipitation" | "temperature";
  units: "mm" | "°C";
  source: "NASA project backend";
  product: string;
  period: string;
  location: string;
  retrievedAt: string;
  warnings: string[];
  points: { label: string; value: number | null; quality?: string }[];
};
const record = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);
const text = (value: unknown, limit = 1000): string => {
  if (typeof value !== "string" || !value.trim() || value.length > limit) throw new Error("Missing chart metadata.");
  return value;
};
const numeric = (value: unknown): number | null => {
  if (value === null) return null;
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Error("Invalid backend chart value.");
  return value;
};

export function parseChartCommands(content: string): { message: string; requests: ChartRequest[]; errors: string[] } {
  const requests: ChartRequest[] = [];
  const errors: string[] = [];
  let count = 0;
  const message = content.replace(/```earth-chart[ \t]*\r?\n([\s\S]*?)```/g, (_block, json: string) => {
    count += 1;
    try {
      if (json.length > 5000) throw new Error();
      const spec: unknown = JSON.parse(json);
      if (!record(spec) || Object.keys(spec).sort().join(",") !== "operation,parameters"
        || !["series", "climograph"].includes(String(spec.operation)) || !record(spec.parameters)) throw new Error();
      requests.push(spec as ChartRequest);
    } catch {
      errors.push("A chart request was invalid. No model-supplied data was plotted.");
    }
    return "";
  }).trim();
  if (count > 2) return { message, requests: [], errors: ["At most two backend chart queries are allowed per answer."] };
  return { message, requests, errors };
}

export function chartsFromBackend(result: unknown, command: ChartRequest): ChatChart[] {
  if (!record(result) || result.source !== "NASA project backend" || result.operation !== command.operation
    || !record(result.data)) throw new Error("Untrusted chart source.");
  const retrievedAt = text(result.retrieved_at, 80);
  if (!Number.isFinite(Date.parse(retrievedAt))) throw new Error("Invalid chart provenance time.");
  const data = result.data;
  const common = { source: "NASA project backend" as const, retrievedAt };
  if (command.operation === "series") {
    if (!record(data.meta) || !Array.isArray(data.series) || !data.series.length || data.series.length > 600) {
      throw new Error("Chart requires 1–600 backend periods; request a shorter period or coarser frequency.");
    }
    const meta = data.meta;
    if (meta.provider !== command.parameters.provider) throw new Error("Chart provider differs from the query.");
    const temperature = meta.provider === "local_temperature" || meta.provider === "local_temperature_daily";
    const units = temperature ? "°C" : "mm";
    if (meta.units !== units || !record(meta.location)) throw new Error("Unsupported chart units/location.");
    const frequency = text(meta.frequency, 20);
    if (!["daily", "weekly", "monthly", "annual"].includes(frequency)) throw new Error("Unknown chart frequency.");
    const anomaly = meta.remove_seasonality === true;
    const points = data.series.map(row => {
      if (!record(row) || typeof row.date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(row.date)) {
        throw new Error("Invalid backend chart period.");
      }
      const quality = text(row.quality, 20);
      if (!["final", "preliminary", "mixed", "missing"].includes(quality)) throw new Error("Invalid chart quality.");
      return { label: row.date, value: numeric(anomaly ? row.analysis_value : row.value), quality };
    });
    if (!points.some(p => p.value !== null) || points.some((p, i) => i > 0 && p.label <= points[i - 1].label)) {
      throw new Error("Chart has no observations or unordered periods.");
    }
    const variable = temperature ? "temperature" : "precipitation";
    const period = `${text(meta.start_date, 10)} to ${text(meta.end_date, 10)}`;
    return [{ ...common, id: `series-${variable}-${period}`, variable, units,
      title: `${frequency[0].toUpperCase() + frequency.slice(1)} ${variable}${anomaly ? " anomalies" : ""}`,
      kind: temperature || anomaly || ["daily", "weekly"].includes(frequency) ? "line" : "bar",
      product: text(meta.product), period,
      location: typeof meta.location.name === "string" ? text(meta.location.name) : text(JSON.stringify(meta.location), 1000),
      warnings: Array.isArray(data.warnings) ? data.warnings.slice(0, 20).map(w => text(w)) : [],
      points }];
  }
  if (data.enough !== true || !Array.isArray(data.months) || data.months.length !== 12) {
    throw new Error("The backend does not have enough common months for this climograph.");
  }
  return (["precipitation", "temperature"] as const).map(variable => {
    const points = (data.months as unknown[]).map((row, index) => {
      if (!record(row) || row.month !== index + 1) throw new Error("Invalid climograph month.");
      return { label: String(index + 1).padStart(2, "0"),
        value: numeric(row[variable === "precipitation" ? "precipitation_mm" : "temperature_c"]) };
    });
    if (!points.some(p => p.value !== null)) throw new Error("No climograph observations.");
    return { ...common, id: `climograph-${variable}-${text(data.span)}`, variable,
      title: `Climograph: monthly ${variable}`, units: variable === "precipitation" ? "mm" : "°C",
      kind: variable === "precipitation" ? "bar" : "line", product: text(data.products),
      period: text(data.span), location: text(data.place),
      warnings: typeof data.note === "string" && data.note ? [text(data.note)] : [], points };
  });
}
