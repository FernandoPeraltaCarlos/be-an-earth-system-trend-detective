import assert from "node:assert/strict";
import test from "node:test";
import { parseChartCommands, chartsFromBackend } from "../src/lib/chat-charts.ts";
import { buildChatMessages } from "../src/lib/chat-protocol.ts";
import { chatReducer, initialChatState } from "../src/lib/chat-state.ts";

const parameters = { provider: "local_temperature", location: { type: "point", latitude: 19.43, longitude: -99.13 },
  start_date: "2024-01-01", end_date: "2024-12-31", frequency: "monthly" };
const command = { operation: "series" as const, parameters };
const envelope = () => ({
  source: "NASA project backend", operation: "series", retrieved_at: "2026-11-15T19:00:00+00:00",
  data: { meta: { provider: "local_temperature", units: "°C", product: "MERRA-2", frequency: "monthly",
    start_date: "2024-01-01", end_date: "2024-12-31", location: parameters.location, remove_seasonality: false },
  series: [{ date: "2024-01-01", value: 11.9326171875, analysis_value: -2.3, quality: "final" },
    { date: "2024-02-01", value: null, analysis_value: null, quality: "missing" }],
  warnings: ["Short period: do not infer climate-change attribution."] },
});

test("chart directives contain queries, never model-authored data or executable rendering", () => {
  const parsed = parseChartCommands(`Answer.\n\`\`\`earth-chart\n${JSON.stringify(command)}\n\`\`\``);
  assert.equal(parsed.message, "Answer.");
  assert.deepEqual(parsed.requests, [command]);
  for (const unsafe of [
    { ...command, data: [999] }, { ...command, url: "http://169.254.169.254" },
    { ...command, code: "alert(1)" }, { operation: "terminal", parameters: {} },
  ]) {
    const result = parseChartCommands(`Text\n\`\`\`earth-chart\n${JSON.stringify(unsafe)}\n\`\`\``);
    assert.equal(result.requests.length, 0);
    assert.ok(result.errors.length);
    assert.ok(!result.message.includes("earth-chart"));
  }
  const tooMany = parseChartCommands(Array(3).fill(`\`\`\`earth-chart\n${JSON.stringify(command)}\n\`\`\``).join("\n"));
  assert.equal(tooMany.requests.length, 0);
});

test("temperature graph preserves actual precision, missing gaps and backend provenance", () => {
  const [chart] = chartsFromBackend(envelope(), command);
  assert.equal(chart.kind, "line");
  assert.equal(chart.units, "°C");
  assert.equal(chart.points[0].value, 11.9326171875);
  assert.equal(chart.points[1].value, null);
  assert.equal(chart.points[1].quality, "missing");
  assert.equal(chart.product, "MERRA-2");
  assert.ok(chart.warnings[0].includes("Short period"));
  assert.equal(chart.source, "NASA project backend");
});

test("anomalies use backend analysis_value, never local recalculation", () => {
  const result = envelope();
  result.data.meta.remove_seasonality = true;
  const [chart] = chartsFromBackend(result, command);
  assert.equal(chart.points[0].value, -2.3);
  assert.ok(chart.title.toLowerCase().includes("anomal"));
});

test("malformed, unbounded and mismatched backend chart payloads fail closed", () => {
  for (const mutate of [
    (r: ReturnType<typeof envelope>) => { r.source = "model"; },
    (r: ReturnType<typeof envelope>) => { r.data.meta.units = "K"; },
    (r: ReturnType<typeof envelope>) => { r.data.series[0].value = Infinity; },
    (r: ReturnType<typeof envelope>) => { r.data.series = Array(601).fill(r.data.series[0]); },
  ]) {
    const result = envelope(); mutate(result);
    assert.throws(() => chartsFromBackend(result, command));
  }
});

test("climograph produces independent rain and temperature scales with backend numbers", () => {
  const result = { source: "NASA project backend", operation: "climograph", retrieved_at: "2026-11-15T19:00:00Z",
    data: { enough: true, place: "Cell (19.45, -99.15)", span: "2024-01 to 2024-12",
      products: "IMERG + MERRA-2", note: "Few years, not a long-term normal.",
      months: Array.from({ length: 12 }, (_, i) => ({ month: i + 1, precipitation_mm: i + 5.2, temperature_c: i + 11.93 })) } };
  const charts = chartsFromBackend(result, { operation: "climograph", parameters: {} });
  assert.equal(charts.length, 2);
  assert.deepEqual(charts.map(c => c.units), ["mm", "°C"]);
  assert.equal(charts[0].kind, "bar");
  assert.equal(charts[1].points[0].value, 11.93);
  assert.ok(charts[0].warnings[0].includes("not a long-term normal"));
});

test("chart attachments remain with the answer but are never replayed as model history", () => {
  const charts = chartsFromBackend(envelope(), command);
  const question = { role: "user" as const, content: "Plot temperature" };
  let state = chatReducer(initialChatState, { type: "connection", connected: true });
  state = chatReducer(state, { type: "send", messages: [question] });
  state = chatReducer(state, { type: "answer", content: "Graph below", charts });
  assert.deepEqual(state.messages[1].charts, charts);
  const messages = buildChatMessages(state.messages, "Explain it");
  assert.deepEqual(Object.keys(messages[1]).sort(), ["content", "role"]);
  state = chatReducer(state, { type: "send", messages });
  assert.deepEqual(state.messages[1].charts, charts, "A follow-up must not delete earlier visible charts.");
  state = chatReducer(state, { type: "failure", error: "Busy", offline: false });
  assert.deepEqual(state.messages[1].charts, charts, "An unsuccessful follow-up must preserve previous charts.");
});
