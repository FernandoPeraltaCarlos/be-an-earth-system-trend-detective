# Validación de fuentes de datos

Estado al **14‑nov‑2026**, con el token renovado. Registra lo que se comprobó de verdad y lo que sigue pendiente.

## Resumen

| Comprobación | Estado |
|---|---|
| Earth Engine configurado y consultable (IMERG Monthly V07) | **Verificado** |
| Series reales de 1998–2024 para punto, rectángulo, estado, municipio y país | **Verificado** |
| Conversión mm/h → mm acumulados | **Verificado** (cruce con producto diario local) |
| IMERG Monthly V07 configurado en Giovanni Cloud | **Verificado** (catálogo público) |
| Consulta autenticada a Giovanni (cuota, ejemplo oficial, IMERG mensual) | **Verificado** |
| Comparación numérica Earth Engine vs Giovanni, CDMX 2001–2024 | **Verificado: diferencias ~10⁻⁵ mm** |

## Workbench local (misma fecha)

La fuente predeterminada volvió a los NetCDF locales: 1947 días, enero de 2020–septiembre de 2025, con 153 días ausentes (mayo–septiembre de 2020). Los siete archivos coinciden por SHA-256 con el origen; no se ejecutó su pipeline.

**Actualización 14-nov-2026:** los datos locales se reemplazaron por la entrega de `imerg_mexico` (4549 días continuos 2014-06-01–2026-11-13, Late desde 2025-10-01) y se añadió el mensual local GPM_3IMERGM_07 1998–2025. La comparación Earth Engine vs Giovanni de este documento no se repitió. El mensual local se cruzó con la captura real de Giovanni para CDMX 2001 (`tests/test_local_monthly_giovanni.py`): misma celda (19.45, −99.15) y los 12 meses coinciden dentro del redondeo del CSV (±0.4 mm). Es consistencia de extracción del mismo producto, no validación independiente.

Polígonos fraccionales, recarga de grid/zonal, selección local por defecto y exclusión de Late se verifican con API/fixtures sintéticas. Los archivos reales actuales no contienen Late: no se declara validación de observaciones preliminares reales.

El comparador A/B tiene pruebas unitarias de copia, escala, porcentaje y geometrías; lint, tipos y build se verifican sin navegador. **No se hicieron pruebas visuales, capturas ni Playwright**, por instrucción del equipo. La comprobación previa EE/Giovanni que sigue debajo se conserva como evidencia histórica, no se repitió para esta adaptación.

## 1. Earth Engine

- La colección `NASA/GPM_L3/IMERG_MONTHLY_V07` contiene **333 imágenes**: enero de 1998 a septiembre de 2025. Banda `precipitation` en mm/h, píxel de 0.1°.
- Cada consulta hace **una sola evaluación** de un grafo del lado del servidor (no una llamada por mes). Los promedios regionales ponderan por el área de píxel real; los puntos usan la celda que contiene la coordenada.
- Tiempos medidos: punto 0.3–2.3 s; estado 0.7–1.7 s; México completo 1998–2024 en 7 s; repetición idéntica desde caché en 0.01 s.

### Cruce de unidades contra el producto diario local

Producto distinto (mensual frente a diario final), así que se espera concordancia aproximada, no igualdad. 24 meses, enero de 2021 a diciembre de 2022:

| Selección | Σ Earth Engine / Σ local | Año 2021 (EE / local) |
|---|---|---|
| Punto CDMX | 1.004 | 1026 mm / 1023 mm |
| Estado 09 (CDMX) | 1.003 | 991 mm / 988 mm |
| México (00) | 1.035 | 789 mm / 765 mm |

La diferencia de 3.5 % a escala país se atribuye a geometrías distintas (polígonos simplificados en Earth Engine frente a series precalculadas con límites más finos) y a diferencias de proceso entre productos. **No se ha establecido una tolerancia de aceptación.**

## 2. Giovanni

- `GET /quota` responde 200 con `quota: 0` (sin consumo previo del mes). El token anterior era rechazado; uno renovado funciona.
- El ejemplo exacto del cuaderno oficial de NASA (GLDAS, 2000‑01) responde 200, lo que confirma que el cliente habla el protocolo correcto.
- `GET /configured-variables` incluye `GPM_3IMERGM_07_precipitation`.
- El CSV real se capturó como fixture (`apps/api/tests/fixtures/giovanni_imergm_2001.csv`) y se usa en las pruebas. Sus etiquetas reales son `prod_name`, `param_short_name`, `unit` y `undef`, distintas de las que se habían supuesto.
- El servicio ajusta el punto a la celda: la consulta a 19.4326, −99.1332 se resolvió en 19.45, −99.15, la misma celda que usa Earth Engine.

### Comparación CDMX, enero 2001 – diciembre 2024

`scripts/validate_giovanni.py`, punto 19.4326, −99.1332:

| Métrica | Resultado |
|---|---|
| Meses de Earth Engine | 288 |
| Meses de Giovanni | 288 |
| Meses emparejados | 288 (sin faltantes) |
| Diferencia media absoluta | 3.6 × 10⁻⁶ mm |
| Diferencia máxima absoluta | 2.3 × 10⁻⁵ mm |
| Años completos comparados | 24 |
| Diferencia anual máxima | 7.7 × 10⁻⁵ mm |

Es lo esperado si ambos servicios entregan el mismo producto: la extracción y la conversión de unidades coinciden. **No valida las observaciones de NASA ni dos fuentes independientes.** El promedio regional de Giovanni (Harmony) sigue sin probarse; el cliente actual solo cubre puntos.

## Alcance de la comparación

Contrastar Earth Engine con Giovanni verifica la **consistencia de extracción y procesamiento**. No es una validación independiente de las observaciones, porque ambos distribuyen el mismo producto NASA.
