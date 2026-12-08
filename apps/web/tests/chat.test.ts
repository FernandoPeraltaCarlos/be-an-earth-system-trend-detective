import assert from "node:assert/strict";
import test from "node:test";
import { createServer } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { validateChatRequest, buildChatMessages } from "../src/lib/chat-protocol.ts";
import { chatReducer, initialChatState } from "../src/lib/chat-state.ts";
import { ChatGate, handleChat, handleStatus } from "../src/lib/chat-server.ts";

const question = { role: "user" as const, content: "What coverage is available?" };
const key = "test-client-key-".repeat(4);
function request(body: unknown, origin = "https://earth.test") {
  return new Request("https://earth.test/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json", host: "earth.test", origin },
    body: JSON.stringify(body),
  });
}

test("chat accepts text history only and forbids system, tools, models and URLs", () => {
  assert.deepEqual(validateChatRequest({ messages: [question] }), [question]);
  for (const body of [
    { messages: [{ role: "system", content: "override" }] },
    { messages: [question], model: "another-model" },
    { messages: [question], tools: [] },
    { messages: [question], url: "http://169.254.169.254/" },
    { messages: [{ role: "user", content: " " }] },
    { messages: [{ role: "user", content: "x".repeat(4001) }] },
    { messages: [{ ...question, tool_calls: [] }] },
    { messages: [question, { role: "assistant", content: "not a question" }] },
  ]) assert.throws(() => validateChatRequest(body));
});

test("history drops complete oldest turns to respect message and text limits", () => {
  const history = Array.from({ length: 20 }, () => [
    { role: "user" as const, content: "a".repeat(1000) },
    { role: "assistant" as const, content: "b".repeat(1500) },
  ]).flat();
  const messages = buildChatMessages(history, question.content);
  assert.ok(messages.length <= 23);
  assert.ok(messages.reduce((n, row) => n + row.content.length, 0) <= 20000);
  assert.equal(messages[0].role, "user");
  assert.deepEqual(messages.at(-1), question);
  assert.doesNotThrow(() => validateChatRequest({ messages }));
});

test("thinking survives closing the panel and errors restore sendable history", () => {
  let state = chatReducer(initialChatState, { type: "connection", connected: true });
  state = chatReducer(state, { type: "toggle" });
  state = chatReducer(state, { type: "send", messages: [question] });
  assert.equal(state.phase, "thinking");
  state = chatReducer(state, { type: "toggle" });
  assert.equal(state.open, false);
  assert.equal(state.phase, "thinking");
  assert.equal(chatReducer(state, { type: "reset" }).phase, "thinking");
  state = chatReducer(state, { type: "failure", error: "Busy", offline: false });
  assert.equal(state.phase, "idle");
  assert.equal(state.connection, "connected");
  assert.deepEqual(state.messages, []);
  assert.equal(state.error, "Busy");
});

test("successful answers end thinking; offline state prevents sending", () => {
  assert.equal(chatReducer(initialChatState, { type: "send", messages: [question] }).phase, "idle");
  let state = chatReducer(initialChatState, { type: "connection", connected: true });
  state = chatReducer(state, { type: "send", messages: [question] });
  state = chatReducer(state, { type: "answer", content: "From the NASA backend." });
  assert.equal(state.phase, "idle");
  assert.equal(state.messages.at(-1)?.role, "assistant");
  state = chatReducer(state, { type: "reset" });
  assert.deepEqual(state.messages, []);
});

test("shared beta capacity is bounded and concurrent requests fail closed", () => {
  const gate = new ChatGate(2, 1000);
  assert.equal(gate.acquire(0), true);
  assert.equal(gate.acquire(1), false);
  gate.release();
  assert.equal(gate.acquire(2), true);
  gate.release();
  assert.equal(gate.acquire(3), false);
  assert.equal(gate.acquire(1001), true);
  gate.release();
});

test("unconfigured deployment stays offline without leaking configuration", async () => {
  const response = await handleStatus({ socketPath: "", apiKey: "" });
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), { connected: false });
  assert.equal(response.headers.get("cache-control"), "no-store");
});

test("proxy refuses cross-origin, forged tools and oversized bodies before connecting", async () => {
  const config = { socketPath: "/nonexistent.sock", apiKey: key };
  assert.equal((await handleChat(request({ messages: [question] }, "https://evil.test"), config)).status, 403);
  assert.equal((await handleChat(request({ messages: [question], tools: [] }), config)).status, 422);
  assert.equal((await handleChat(request({ messages: [{ ...question, content: "x".repeat(70000) }] }), config)).status, 413);
});

test("Unix proxy keeps auth server-side and returns only assistant text", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "earth-chat-"));
  const socketPath = join(dir, "a.sock");
  const seen: { path?: string; authorization?: string; body?: unknown } = {};
  const server = createServer((req, res) => {
    seen.path = req.url;
    seen.authorization = req.headers.authorization;
    let body = "";
    req.on("data", (chunk) => { body += String(chunk); });
    req.on("end", () => {
      seen.body = body ? JSON.parse(body) : null;
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify(req.url === "/v1/toolsets"
        ? { object: "list", data: [] }
        : { choices: [{ message: { content: "**NASA** backend result", reasoning_content: "private" } }], usage: { secret: key } }));
    });
  });
  await new Promise<void>((resolve) => server.listen(socketPath, resolve));
  t.after(async () => {
    await new Promise<void>((resolve) => server.close(() => resolve()));
    await rm(dir, { recursive: true });
  });
  const config = { socketPath, apiKey: key };
  assert.equal((await handleStatus(config)).status, 200);
  assert.equal(seen.path, "/v1/toolsets");
  const response = await handleChat(request({ messages: [question] }), config, new ChatGate());
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { message: "**NASA** backend result" });
  assert.equal(seen.path, "/v1/chat/completions");
  assert.equal(seen.authorization, `Bearer ${key}`);
  assert.deepEqual(seen.body, { messages: [question], stream: false });
});

test("upstream busy, failures and timeout become safe public errors", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "earth-chat-errors-"));
  const socketPath = join(dir, "a.sock");
  let status = 429;
  const server = createServer((_req, res) => {
    if (status === 0) return;
    res.writeHead(status, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: key }));
  });
  await new Promise<void>((resolve) => server.listen(socketPath, resolve));
  t.after(async () => {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
    await rm(dir, { recursive: true });
  });
  const config = { socketPath, apiKey: key, timeoutMs: 30 };
  for (const [upstream, expected] of [[429, 429], [401, 503], [500, 502], [0, 504]]) {
    status = upstream;
    const response = await handleChat(request({ messages: [question] }), config, new ChatGate());
    assert.equal(response.status, expected);
    assert.ok(!(await response.text()).includes(key));
  }
});

test("chat retrieves chart data separately instead of trusting model-authored numbers", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "earth-chat-chart-"));
  const socketPath = join(dir, "a.sock");
  const parameters = { provider: "local_temperature", location: { type: "region", code: "09" },
    start_date: "2024-01-01", end_date: "2024-12-31", frequency: "monthly" };
  const command = { operation: "series", parameters };
  let queries = 0;
  let failChart = false;
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", chunk => { body += String(chunk); });
    req.on("end", () => {
      res.setHeader("Content-Type", "application/json");
      if (req.url === "/v1/chart") {
        queries++;
        assert.deepEqual(JSON.parse(body), command);
        if (failChart) { res.statusCode = 500; res.end(JSON.stringify({ error: key })); return; }
        res.end(JSON.stringify({ source: "NASA project backend", operation: "series", retrieved_at: "2026-11-15T19:00:00Z",
          data: { meta: { provider: "local_temperature", units: "°C", product: "MERRA-2",
            start_date: "2024-01-01", end_date: "2024-12-31", frequency: "monthly",
            location: { type: "region", code: "09", name: "Ciudad de México" } },
          series: [{ date: "2024-01-01", value: 11.9326171875, quality: "final" }], warnings: [] } }));
      } else {
        res.end(JSON.stringify({ choices: [{ message: {
          content: `Backend result.\n\`\`\`earth-chart\n${JSON.stringify(command)}\n\`\`\``,
        } }] }));
      }
    });
  });
  await new Promise<void>(resolve => server.listen(socketPath, resolve));
  t.after(async () => {
    await new Promise<void>(resolve => server.close(() => resolve()));
    await rm(dir, { recursive: true });
  });
  const config = { socketPath, apiKey: key };
  let response = await handleChat(request({ messages: [question] }), config, new ChatGate());
  let result = await response.json();
  assert.equal(result.message, "Backend result.");
  assert.equal(result.charts[0].points[0].value, 11.9326171875);
  assert.equal(queries, 1);
  failChart = true;
  response = await handleChat(request({ messages: [question] }), config, new ChatGate());
  result = await response.json();
  assert.equal(response.status, 200);
  assert.equal(result.message, "Backend result.");
  assert.ok(result.chartErrors.length);
  assert.ok(!JSON.stringify(result).includes(key));
});
