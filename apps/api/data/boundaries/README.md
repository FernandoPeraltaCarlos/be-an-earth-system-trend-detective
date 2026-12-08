# Límites INEGI para Earth Engine

Copiados sin modificaciones el 14‑nov‑2026 desde `NASAHackathonDataAccess/app/static/boundaries`:

- `estados.geojson`: 32 estados, simplificados a ~1 km.
- `municipios/{CVE_ENT}.geojson`: 32 archivos, 2478 municipios, simplificados a ~250 m.

Fuente declarada: INEGI, Marco Geoestadístico, Encuesta Intercensal 2025 (ed. 2026).

El backend envía estos polígonos a Earth Engine. Como están simplificados, el área y las celdas cubiertas pueden diferir de las series precalculadas locales (que usan geometrías de ~50 m). El país (`00`) se obtiene uniendo los estados. No se copió el `catalogo.json` del ejemplo: el catálogo se construye con estos archivos.
