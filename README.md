# Earth Trend Detective

NASA Space Apps Challenge 2026 — **Be An Earth System Trend Detective!**

An interactive workspace for exploring precipitation and temperature observations
and comparing Earth-system trends across regions. It combines bundled datasets
for Mexico with optional Earth Engine precipitation access for other parts of
the world, within the selected data product's coverage. Select a point, draw a
rectangle or polygon, compare A | B panels, and inspect time series, maps and
statistical measures. The interface includes a landing page and a scientific
workbench.

Live demo: https://be-an-earth-system-trend-detective.devstoremx.xyz/app

## Why this repository was created

This repository provides a public, reproducible home for Earth Trend Detective's
source code, scientific methods and included datasets. It helps researchers,
students and developers understand the implementation, run analyses locally,
and adapt the project to additional regions and data sources. It includes the
application, its optional chat interface and responsive controls.

Only environment templates are included. Service-account files, access tokens,
private environment files, server-specific deployment files, logs and backups
are excluded. Local analyses work without production accounts. Earth Engine,
Giovanni and the external assistant core require separate optional setup.

## What the project does

- Explore NASA precipitation and temperature observations, with geographic
  coverage determined by the selected provider and dataset.
- Analyze regions beyond Mexico through the optional Earth Engine monthly
  precipitation provider, within the product's available coverage.
- Select points and editable rectangles/polygons, or use predefined INEGI
  states and municipalities for Mexico.
- Compare independent or shared A | B configurations and synchronized maps.
- Display precipitation/temperature layers, time series and climographs.
- Calculate exploratory trends, seasonal comparisons, rainfall/drought measures
  and temperature/combined measures, with uncertainty and coverage warnings.
- Offer an optional conversational interface connected to a separately operated
  agent through authenticated server-side routes.

The tool is exploratory: it does not establish causal relationships or attribute
climate change. Product limitations, missing data and preliminary observations
are reported instead of silently replacing or inventing observations.

### Geographic coverage

- **Bundled local datasets:** precipitation and temperature for Mexico, available
  without credentials. The INEGI regional catalog also covers Mexico.
- **Earth Engine:** optional monthly precipitation queries for points, rectangles
  and polygons in other parts of the world where the selected NASA collection
  provides observations. This requires a configured Earth Engine account and is
  subject to the provider's date, area and request limits.
- **Temperature in this snapshot:** uses the included MERRA-2 datasets for Mexico;
  worldwide temperature data are not bundled.

## Technologies

| Layer | Technologies and purpose |
|---|---|
| Web application | Next.js 16, React 19 and TypeScript; separate landing/workbench layouts |
| Maps | Leaflet, React Leaflet and Geoman for maps, region selection and editable shapes |
| Charts | Recharts for time series, comparisons, climographs and optional assistant charts |
| API | FastAPI and Pydantic on Python 3.12, served by Uvicorn |
| Scientific data | xarray, netCDF4, Dask, NumPy and pandas for local NetCDF datasets and aggregation |
| Statistics | SciPy and pyMannKendall for trend tests, uncertainty and scientific measures |
| Geometry | Shapely and pyproj for polygon validation, spatial weighting and coordinates |
| Deployment | Docker and Docker Compose; Nginx routes web/API through a single origin |
| Optional agent | External Hermes runtime, MCP, a project-owned Python bridge and rootless Podman |
| Verification | pytest, Node's test runner, TypeScript and jsdom; historical Playwright scripts are also retained |

The assistant uses Next.js server routes and an authenticated Unix-socket bridge.
Project-owned bridge, MCP tools and reproducible setup are included in
[`agent/`](agent/README.md). Hermes is an external runtime dependency; each
operator supplies their own model configuration and credentials.

## Run the complete application with Docker

Requirements: Docker with Compose 2.24 or later.

```bash
git clone https://github.com/FernandoPeraltaCarlos/be-an-earth-system-trend-detective.git
cd be-an-earth-system-trend-detective
docker compose -f docker-compose.public.yml up --build -d
```

- Landing page: http://localhost:8030/
- Workbench: http://localhost:8030/app
- API health: http://localhost:8030/backend/api/v1/health
- OpenAPI schema: http://localhost:8030/backend/openapi.json

The web application uses `/backend` on the same origin; Nginx forwards these
requests to FastAPI. No NASA account or API key is needed for bundled local
analyses. The assistant shows Offline until an external agent is configured.

The gateway binds to localhost by default. To use a different port:

```bash
WEB_PORT=8031 docker compose -f docker-compose.public.yml up --build -d
```

For another server, configure its HTTPS proxy and an appropriate
`PUBLIC_BIND_ADDRESS`. This repository does not change DNS or install routes in
an external reverse proxy.

```bash
docker compose -f docker-compose.public.yml ps
docker compose -f docker-compose.public.yml logs --tail=50 api web gateway
docker compose -f docker-compose.public.yml down
```

## Local development

Additional requirements: Node 24 LTS and npm. Run the API in Docker and Next.js
locally:

```bash
docker compose up --build -d api
cp apps/web/.env.example apps/web/.env.local
npm --prefix apps/web ci
npm --prefix apps/web run dev
```

Workbench: http://localhost:3000/app. API health and interactive API documentation:
http://localhost:8000/api/v1/health and http://localhost:8000/docs.

## Included scientific data

The bundled datasets and geographic boundaries cover Mexico and occupy
approximately 307 MB. NetCDF files and provenance manifests are preserved
unchanged; there is no automatic acquisition pipeline for local datasets.

- **Daily IMERG:** 2014-06-01 through 2026-11-13 at 0.1 degree resolution. Series
  and statistics stop at the last Final observation, 2025-09-30. Later IMERG Late
  data are displayed only on maps; a Late-only series request returns 422.
  See [IMERG provenance](apps/api/data/imerg/README.md).
- **Monthly IMERG:** 1998-01 through 2025-09. This is a separately calibrated
  product and is never silently mixed with daily IMERG in a series.
- **MERRA-2:** monthly temperature from 1998-01 through 2025-09 and daily
  temperature from 2014-06-01 through 2025-09-30, at its native
  0.5 degree x 0.625 degree resolution. See
  [MERRA-2 provenance](apps/api/data/merra2/README.md).
- **INEGI:** geographic boundaries and regional series for Mexico, states and
  municipalities.

Attribution, processing notes and hashes are documented alongside the datasets.
Map backgrounds use external Esri tiles and require an Internet connection.

## Optional integrations

### Earth Engine and Giovanni

The Earth Engine provider queries `NASA/GPM_L3/IMERG_MONTHLY_V07` remotely rather
than limiting selections to the bundled Mexico grid. Use a point, rectangle or
polygon for locations beyond the INEGI catalog; actual availability depends on
the collection's spatial and temporal coverage.

Available API settings are listed in `apps/api/.env.example`. Copy it to the
Git-ignored `apps/api/.env` for private configuration. Keep service-account files
outside the repository.

`docker-compose.ee.yml.example` mounts an external account file supplied through
`EE_CREDENTIALS_HOST_FILE`; configure `EE_PROJECT_ID` in the API environment as
well. Apply that override together with either the API-only or complete Compose
file. Giovanni uses `EARTHDATA_TOKEN` only in backend requests and explicit
validation scripts. Local providers continue to work without these settings.

### Conversational assistant

The UI, server routes, bridge, MCP tools and tests are included. Follow
[`agent/README.md`](agent/README.md) to build the external Hermes runtime and
configure your own compatible model provider and backend. Without that optional
setup, the assistant reports Offline while the rest of the application remains
available.

To connect a compatible Unix-socket agent, set its private client token in
`apps/web/.env.local` and use `docker-compose.chat.yml.example` with the complete
Compose file. Supply the socket directory through `EARTH_AGENT_SOCKET_DIR` and
optionally select the generated client file with `EARTH_AGENT_CLIENT_ENV_FILE`.
See the [assistant contract and limitations](apps/web/CHATBOT.md).
Never prefix private tokens with `NEXT_PUBLIC_` or pass them as build arguments.

## Main API routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Process health |
| GET | `/api/v1/datasets/precipitation` | Dataset metadata and coverage |
| GET | `/api/v1/regions` | Regional catalog |
| POST | `/api/v1/trend` | Time series and trends |
| GET | `/api/v1/map/precipitation` | Precipitation raster |
| GET | `/api/v1/measures` | Available scientific measures |
| POST | `/api/v1/measure` | Calculate a measure |

Prefix these routes with `/backend` when using the complete Compose stack.
The OpenAPI schema also describes temperature, climograph and combined-analysis
endpoints.

## Verification without a browser

```bash
docker compose run --rm api python -m pytest -q -p no:cacheprovider
npm --prefix apps/web run test:unit
npm --prefix apps/web run build
```

Remote-provider tests require explicit opt-in, separate credentials and provider
quota. They are not required for local verification. Node component tests use
jsdom without opening a browser. Historical Playwright scripts are retained but
are not part of this verification procedure.

## Private files and future updates

Commit only environment templates without real secrets. Keep service accounts,
tokens, private `.env` files, sockets, logs and backups out of Git. Before
publishing updates, review the selected files and scan the changes for secrets.
