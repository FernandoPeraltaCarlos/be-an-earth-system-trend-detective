// Node-only module. Import from Route Handlers, never from client components.
import { request as httpRequest } from "node:http";
import { validateChatRequest } from "./chat-protocol.ts";
import { parseChartCommands, chartsFromBackend } from "./chat-charts.ts";
import type { ChatChart } from "./chat-charts.ts";

type AgentConfig = { socketPath: string; apiKey: string; timeoutMs?: number };
class ChatError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export class ChatGate {
  private limit: number;
  private windowMs: number;
  private start: number | null = null;
  private count = 0;
  private active = false;
  constructor(limit = 30, windowMs = 3600000) { this.limit = limit; this.windowMs = windowMs; }
  acquire(now = Date.now()) {
    if (this.active) return false;
    if (this.start === null || now - this.start >= this.windowMs) {
      this.start = now; this.count = 0;
    }
    if (this.count >= this.limit) return false;
    this.count += 1; this.active = true;
    return true;
  }
  release() { this.active = false; }
}
const sharedGate = new ChatGate();
const responseHeaders = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
function configured(): AgentConfig {
  return { socketPath: process.env.EARTH_AGENT_SOCKET ?? "", apiKey: process.env.EARTH_AGENT_API_KEY ?? "" };
}
function requireConfig(config: AgentConfig) {
  if (!config.socketPath.startsWith("/") || config.apiKey.length < 32) {
    throw new ChatError(503, "The assistant is offline. Please try again later.");
  }
}

async function agentRequest(path: "/v1/toolsets" | "/v1/chat/completions" | "/v1/chart",
  config: AgentConfig, body?: unknown, signal?: AbortSignal): Promise<unknown> {
  requireConfig(config);
  const payload = body === undefined ? null : Buffer.from(JSON.stringify(body));
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      req.destroy(new ChatError(504, "The assistant took too long. Try a shorter question or period."));
    }, config.timeoutMs ?? (body === undefined ? 4000 : 150000));
    const req = httpRequest({
      socketPath: config.socketPath, path, method: payload ? "POST" : "GET", agent: false, signal,
      headers: { Authorization: `Bearer ${config.apiKey}`, "Content-Type": "application/json",
        ...(payload ? { "Content-Length": payload.length } : {}) },
    }, (res) => {
      const chunks: Buffer[] = [];
      let bytes = 0;
      res.on("data", (chunk: Buffer) => {
        bytes += chunk.length;
        if (bytes > 256000) {
          req.destroy(new ChatError(502, "The assistant returned too much data. Narrow your question."));
        } else chunks.push(chunk);
      });
      res.on("error", (error) => { clearTimeout(timer); reject(error); });
      res.on("end", () => {
        clearTimeout(timer);
        const status = res.statusCode ?? 502;
        if (status === 429) return reject(new ChatError(429, "The beta assistant is busy. Please try again shortly."));
        if (status === 401 || status === 403) return reject(new ChatError(503, "The assistant is offline. Please try again later."));
        if (status < 200 || status >= 300) return reject(new ChatError(502, "The assistant could not complete this request. Please try again."));
        try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
        catch { reject(new ChatError(502, "The assistant returned an unreadable response.")); }
      });
    });
    req.on("error", (error) => { clearTimeout(timer); reject(error); });
    req.end(payload);
  });
}

async function readBody(request: Request): Promise<unknown> {
  if (Number(request.headers.get("content-length") ?? 0) > 65000) {
    throw new ChatError(413, "Conversation too large. Start a new chat.");
  }
  const reader = request.body?.getReader();
  if (!reader) throw new ChatError(422, "A question is required.");
  let timer: ReturnType<typeof setTimeout>;
  const deadline = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new ChatError(408, "Request timed out. Please try again.")), 10000);
  });
  const chunks: Uint8Array[] = [];
  let bytes = 0;
  try {
    while (true) {
      const { value, done } = await Promise.race([reader.read(), deadline]);
      if (done) break;
      bytes += value.byteLength;
      if (bytes > 65000) throw new ChatError(413, "Conversation too large. Start a new chat.");
      chunks.push(value);
    }
    try { return JSON.parse(Buffer.concat(chunks).toString("utf8")); }
    catch { throw new ChatError(422, "Send a valid text conversation."); }
  } finally {
    clearTimeout(timer!);
    void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function handleStatus(config = configured()): Promise<Response> {
  try {
    await agentRequest("/v1/toolsets", config);
    return Response.json({ connected: true }, { headers: responseHeaders });
  } catch {
    return Response.json({ connected: false }, { status: 503, headers: responseHeaders });
  }
}

export async function handleChat(request: Request, config = configured(), gate = sharedGate): Promise<Response> {
  let acquired = false;
  try {
    const origin = request.headers.get("origin");
    let sameOrigin = false;
    try { sameOrigin = !!origin && new URL(origin).host === (request.headers.get("host") ?? new URL(request.url).host); }
    catch { /* Invalid or opaque origins are rejected. */ }
    if (!sameOrigin || request.headers.get("sec-fetch-site") === "cross-site") {
      throw new ChatError(403, "Open the assistant from this website.");
    }
    if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
      throw new ChatError(415, "Send a JSON text conversation.");
    }
    let messages;
    const body = await readBody(request);
    try { messages = validateChatRequest(body); }
    catch (error) { throw new ChatError(422, error instanceof Error ? error.message : "Invalid conversation."); }
    requireConfig(config);
    acquired = gate.acquire();
    if (!acquired) throw new ChatError(429, "The beta assistant is busy or has reached its shared hourly limit. Try again later.");
    const deadline = Date.now() + (config.timeoutMs ?? 150000);
    const result = await agentRequest("/v1/chat/completions", config, { messages, stream: false }, request.signal);
    const content = (result as { choices?: { message?: { content?: unknown } }[] })?.choices?.[0]?.message?.content;
    if (typeof content !== "string" || !content.trim() || content.length > 40000) {
      throw new ChatError(502, "The assistant did not return a readable answer. Please try again.");
    }
    const parsed = parseChartCommands(content);
    const charts: ChatChart[] = [];
    const chartErrors = [...parsed.errors];
    for (const command of parsed.requests) {
      try {
        const remaining = deadline - Date.now();
        if (remaining <= 0) throw new Error("Chart deadline exceeded.");
        const backend = await agentRequest("/v1/chart", { ...config, timeoutMs: Math.min(60000, remaining) },
          command, request.signal);
        charts.push(...chartsFromBackend(backend, command));
      } catch {
        chartErrors.push("This chart could not be loaded from the backend. Try a shorter period or coarser frequency.");
      }
    }
    return Response.json({ message: parsed.message || "Chart requested from the NASA project backend.",
      ...(charts.length ? { charts } : {}), ...(chartErrors.length ? { chartErrors } : {}) }, { headers: responseHeaders });
  } catch (error) {
    const safe = error instanceof ChatError ? error : new ChatError(503, "The assistant is offline. Please try again later.");
    return Response.json({ error: safe.message }, { status: safe.status,
      headers: { ...responseHeaders, ...(safe.status === 429 ? { "Retry-After": "60" } : {}) } });
  } finally {
    if (acquired) gate.release();
  }
}
