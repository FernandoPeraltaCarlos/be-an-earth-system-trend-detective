# Earth assistant beta

The floating assistant is mounted only on `/app`. It keeps conversation history
in page memory, preserves an in-flight answer when minimized, and displays a
connection indicator and a Thinking state. It does not read or change map/form
selections. Authorized tools cover precipitation, monthly/daily temperature,
temperature/combined measures, A|B insights and climographs.

## Server-only connection

Next.js proxies a bounded text conversation through `POST /api/chat`. It uses:

- `EARTH_AGENT_SOCKET`: an absolute path to the mounted bridge Unix socket.
- `EARTH_AGENT_API_KEY`: the dedicated client token, never a model-provider key.

Neither variable may have a `NEXT_PUBLIC_` prefix. Never include the token in
source, build arguments, client props or logs. Without configuration, the chat
reports Offline and the rest of the application continues to work.

`GET /api/chat/status` checks authenticated connectivity to the agent core; it
does not make a model call or guarantee provider quota/availability.

The public copy includes the UI, proxy routes and project-specific agent bridge
and MCP tools under [`agent/`](../../agent/README.md). Hermes is installed as an
external runtime; no personal configuration or credentials are included.
By default the assistant reports Offline.
To connect a compatible core, use `docker-compose.chat.yml.example`: provide a
private `apps/web/.env.local` (or select a generated client env file with
`EARTH_AGENT_CLIENT_ENV_FILE`) and set `EARTH_AGENT_SOCKET_DIR` to the external
socket directory. Only that directory is mounted read-only. The core still
requires bearer authentication. No changes to the NASA API are needed.

## Bounds and limitations

- JSON text only; user/assistant roles, alternating turns, at most 23 messages,
  4,000 characters per question and 20,000 characters of total conversation.
- Outbound model history drops complete oldest turns when needed. The visible
  transcript preserves previous answers and chart attachments until New chat.
- No client-supplied tools, system prompt, model, URL or agent credentials.
- Same-origin POST checks, at most 65 KB of input and a 150-second agent deadline.
- One active request and 30 admitted requests/hour, shared by this single web
  process. This in-memory beta budget resets on restart; it is not user
  authentication or a distributed/durable quota.
- Core and bridge also enforce their own restrictions. Markdown uses GFM with
  HTML and images disabled; external links open with `noopener noreferrer`.
- This version has no generated/downloadable images, maps, browser storage or
  automatic access to the selected map region. Users must specify place/period.

## Native charts

The model requests plots using at most two fenced `earth-chart` JSON blocks,
containing only `operation` (`series` or `climograph`) and validated `parameters`.
The server removes those directives from the reply and fetches the numbers
separately through the private authenticated `/v1/chart` bridge route. Neither
model-authored data nor executable chart configuration is accepted.

`ChatChart.tsx` draws actual Recharts SVG inside the conversation: temperature as
a line, monthly/annual precipitation as bars, and climograph rain/temperature
on independent panels/scales. Missing observations remain null gaps. Each plot
includes backend product, effective location, period, warnings and an accessible
data table preserving the returned numeric precision. Backend anomalies use
`analysis_value`, not local recalculation.

Each series is limited to 600 points; choose a shorter period or coarser frequency.
At most two backend queries (four panels for two climographs) share the existing
150-second response deadline. Failed plots show a warning without losing the
text answer. Measures/insights return text; only series/climographs have native
plot adapters. Chart attachments are never replayed into LLM history.

## Verification

```sh
npm run test:unit
npm run typecheck
npm run lint
npm run build
```

The chat tests exercise validation, history limits, UI state transitions, the
real Node HTTP-over-Unix transport against a fake local agent, authentication,
safe errors, timeouts and capacity limits. They do not use a browser or consume
model quota. Recharts component tests use a Node/jsdom DOM with fixed measurement
fixtures, checking actual SVG shapes, gaps, provenance and tables without starting
a browser. They do not establish pixel-level visual correctness.
Production verification should also check `/api/chat/status`, the
server-rendered `/app`, a real backend-grounded answer and unchanged API health.
