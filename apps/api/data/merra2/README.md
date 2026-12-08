# Temperatura MERRA-2 (local)

Generados el 14-nov-2026 con `scripts/merra2_extract.py` (mensual) y `scripts/merra2_daily_extract.py` (diario) vía `earthaccess` (NASA GES DISC). Misma caja, máscara y 2511 regiones que los archivos IMERG de `data/imerg`; los catálogos de regiones (códigos, nombres, niveles, áreas) se copian de `data/imerg/zonal_monthly.nc`.

## Malla

Nativa de MERRA-2, **0.5° × 0.625°** (38 × 51), sin remuestrear a 0.1°: hacerlo inventaría resolución. Las celdas que no tocan México son NaN (misma convención que IMERG). Unidades: °C (convertido desde K).

## Productos

| Archivo | Producto | Variables | Eje temporal |
|---|---|---|---|
| `merra2_mexico_monthly.nc` / `zonal_monthly.nc` | M2TMNXSLV v5.12.4 | `t2m` (media mensual) | 1998-01 → 2025-09, **idéntico a IMERG mensual** (333 meses) |
| `merra2_mexico_daily.nc` / `zonal_daily.nc` | M2SDNXSLV v5.12.4 | `t2m_max`, `t2m_min`, `t2m_mean` | 2014-06-01 → 2025-09-30, **idéntico a los días IMERG Final** (4140 días) |

Regiones: fracción de celda × cos(lat), renormalizado por celdas con dato; límites INEGI simplificados de `data/boundaries` (a 0.5° la simplificación es despreciable). `n_cells` indica cuántas celdas MERRA-2 toca cada región (mediana 2: municipios pequeños comparten celda).

`merra2_provenance.json` y `merra2_daily_provenance.json` registran producto, ventana, caja, la lista de gránulos y los SHA-256.

## Uso en la API

`Settings.temperature_dir` (por defecto esta carpeta). Si faltan archivos, solo las medidas de temperatura y combinadas responden 503; precipitación no se ve afectada. Las series diarias se rellenan a años calendario completos para que una temporada cortada por el inicio o fin del registro no cuente como completa.

## Avisos

- MERRA-2 es un reanálisis: cambia de flujo de producción en 2001 y 2011; un punto de cambio Pettitt ahí puede ser artefacto.
- 0.5° suaviza extremos locales; el TXx de una estación será mayor.

## SHA-256

```text
2c871d2995c48854cdd849218001897240657de7c6d317ef54e5c9bbd67549d6  merra2_mexico_monthly.nc
817b5dcb84607ebb65bfe801e9222d2d02a205071be0fe1c71b730fa0b23093e  zonal_monthly.nc
2856c3480230baa5cbe58bdae3eec448db301f95ce61f949e047d02b19a955dd  merra2_mexico_daily.nc
b76bc008e0d44463e3c2010edb5e3ec1dd497c4c1da94cd9af93e93dce2bca25  zonal_daily.nc
```
