# Earth Trends agent integration

This directory contains the project-owned agent bridge, MCP tools, operation
catalog, instructions and tests. The model runner is **Hermes**, obtained from
its [official repository](https://github.com/NousResearch/hermes-agent) at commit
`d87e7536e042a9d0668e88d8762769db41018189` during the image build. Hermes source,
personal configuration and user state are not distributed in this repository.

## Architecture

```text
Browser -> Next.js server -> authenticated bridge -> external Hermes runtime
                                  |                         |
                                  |<--- two MCP tools -------|
                                  |
                                  +-> configured model provider
                                  +-> configured Earth Trends backend
```

Hermes runs in a dedicated rootless container on an internal network. Only the
bridge has outbound connectivity. It validates the fixed operation registry
before querying the scientific backend, and forwards model requests to an
operator-selected OpenAI-compatible **Chat Completions** API. There is no generic
HTTP, shell, file, browser or administration tool available to the model.

The provider URL, model identifier and credentials are deployment settings. They
are never selected by a chat request. The provider key stays in the bridge; the
runtime receives an internal bridge credential, and the web server receives
only a separate client credential. Conversations and tool context are sent to the
external provider chosen by the operator. Backend calculations remain the source
of scientific results.

## Requirements

- Linux, Python 3.11 or later and working **rootless Podman**.
- Internet access while building images and from the bridge to the configured
  upstream services. Building the external runtime can take several minutes.
- Your own model-provider account/key and a compatible model that supports tool
  calling and streaming through Chat Completions. The runtime can use streaming
  internally even when the web client requests a complete response.
- An Earth Trends backend reachable from the bridge container.

The container images use Python 3.14, as required by the pinned runtime's current
dependency set. No personal Hermes installation or configuration is used.

## Configure and start

From the repository root:

```bash
cp agent/.env.example agent/.env
chmod 600 agent/.env
# Edit agent/.env with your own API base URL, model identifier, key and backend URL.
python3 agent/agentctl.py init
python3 agent/agentctl.py build
python3 agent/agentctl.py up
python3 agent/agentctl.py status
```

| Variable | Purpose |
|---|---|
| `LLM_BASE_URL` | Your compatible API base URL, such as `https://provider.example/v1` |
| `LLM_MODEL` | Model identifier configured by the operator |
| `LLM_API_KEY` | Private upstream key, supplied only to the bridge |
| `NASA_BACKEND_URL` | Backend API root, ending in `/api/v1` or `/backend/api/v1` |
| `LLM_SESSION_HEADER` | Optional provider-specific affinity/session header name; blank by default |
| `EARTH_AGENT_PREFIX` | Resource-name prefix; default `earth-trends-public` |
| `EARTH_AGENT_PORT` | Authenticated bridge port bound to localhost; default `8644` |
| `EARTH_AGENT_HOME` | Optional separate instance directory; default this `agent/` directory |

For a backend on another server, use its HTTPS URL. For a backend on the same
machine, `host.containers.internal` can address the host, but a service bound
only to `127.0.0.1` may not be reachable from Podman. Configure the backend gateway
to listen on an appropriate reachable host interface and verify its health from
the bridge. The complete application supports `PUBLIC_BIND_ADDRESS` and
`WEB_PORT` for this purpose. Do not bake a production hostname into the registry.

`init` generates three separate random tokens and private files under `secrets/`,
plus `config.yaml`, `state/` and `run/`. Generated configuration and credentials
are ignored by Git; secret files are mode `0600`. Re-running `init` preserves this
instance's tokens and refreshes its configuration. Never copy another agent's
private directories into this project.

```bash
python3 agent/agentctl.py down
python3 agent/agentctl.py restart
```

`down` stops this instance while retaining state. `restart` refreshes configuration
and recreates only its own containers. Resource ownership and container isolation
are checked before stopping existing containers. Containers use non-root users,
read-only root filesystems, dropped capabilities and no-new-privileges.

## Connect the web application

The existing server-side web adapter uses HTTP over `agent/run/agent.sock`.
After starting the agent, run:

```bash
EARTH_AGENT_SOCKET_DIR="$PWD/agent/run" \
EARTH_AGENT_CLIENT_ENV_FILE="$PWD/agent/secrets/client.env" \
docker compose -f docker-compose.public.yml -f docker-compose.chat.yml.example up -d web
```

The generated client file is read only at runtime by the web service. The Unix
socket directory is mounted read-only into the web container; bearer
authentication is still required. Rootless Docker and Podman may map non-root
UIDs differently, so the socket permits cross-container access while the client
token controls authorization. Never give the browser the token, provider key or
an environment variable prefixed with `NEXT_PUBLIC_` containing a secret.

The adapter contract remains:

- `GET /v1/toolsets`: authenticated readiness information.
- `POST /v1/chat/completions`: bounded user/assistant text; model and tools cannot
  be overridden by the caller.
- `POST /v1/chart`: validated `series` or `climograph` queries for native charts.

The bridge's TCP ingress is localhost-only and its core port is not published.
The normal application continues to run with the assistant Offline if it is not
configured. A second instance must use a different home, resource prefix and
port; it will generate its own credentials.

## Tools and scientific scope

`mcp_backend.py` exposes only `available_queries` and `query_nasa_backend`.
`operations.json` defines allowed backend paths and strict input schemas for
dataset information, region lookup, measures, series, climographs and insights.
Coverage and supported providers are determined by that backend. The current
agent schemas support region, point and bounding-box selections; they do not
add arbitrary paths, URLs, polygons or new backend capabilities.

To add a capability, first implement it in the backend, then explicitly extend
the registry and its tests. The model cannot edit the registry. Native charts
contain validated query directives, not model-authored numeric data or code.

## Verification without real model calls

After building the images:

```bash
podman run --rm localhost/earth-trends-public-bridge:v1 \
  python -m unittest -q test_policy.py test_settings.py
python3 agent/test_integration.py
```

Unit tests cover validation, bounded requests, authentication, token isolation,
configuration and ownership checks. The opt-in integration test creates a unique
temporary rootless instance and synthetic model/backend services, checks the
external Hermes runtime, MCP and chat transport, and removes those temporary
resources afterward. It does not call a real model or use provider quota.
The image build also checks the pinned runtime's MCP and API imports.

No browser or visual tests are required. Review and scan changes for secrets
before publishing; never commit `.env`, `config.yaml`, `secrets/`, `state/`,
`run/`, logs, personal configuration or third-party source directories.
