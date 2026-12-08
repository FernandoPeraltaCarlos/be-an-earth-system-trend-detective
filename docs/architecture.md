# Arquitectura — Workbench local de precipitación

## Alcance

Se mantiene Next.js → FastAPI, Recharts y el motor de tendencias existente. El ejemplo externo aporta datos y patrones de interacción; no se copia su aplicación ni se modifica su repositorio.

- Fuente predeterminada: NetCDF NASA locales. Earth Engine mensual: alternativa explícita.
- Punto, rectángulo editable, polígono editable y país/estado/municipio INEGI.
- Paneles independientes A | B, mapas sincronizables y Copiar A → B.
- Acumulados mensuales/anuales, resúmenes crudos, tendencias y anomalías Final.
- Fuera de alcance: descarga, volumen precipitado y reemplazo por Plotly. Raster de lluvia, vistas diaria/semanal y medidas se integraron el 14-nov-2026 (ver sección final).

## Flujo y responsabilidades

```mermaid
flowchart LR
    UI[Next.js: paneles A/B, Leaflet y Recharts] --> HTTP[FastAPI: validación y routers]
    HTTP --> P[Proveedores: local por defecto / Earth Engine]
    P --> DS[NetCDF grid + zonal / IMERG mensual remoto]
    DS --> TS[Acumulación y separación Final-Late]
    TS --> ST[OLS, MK y Sen existentes]
    ST --> UI
```

| Ubicación | Responsabilidad |
|---|---|
| `app/datasets/imerg.py` | Abrir/recargar grid bajo RLock, firmas de archivos, cobertura y flags Late |
| `app/datasets/zonal.py` | Catálogo, series precalculadas y sincronización con la generación de grid |
| `app/polygons.py` | Validar geometrías 2D, límites, vértices y área geodésica |
| `app/timeseries/extract.py` | Punto/bbox y región, recorte temporal y ausencias |
| `app/timeseries/polygon.py` | Fracción de intersección × cos(lat) y área aproximada |
| `app/providers/` | Normalizar producto, unidades y metadatos; Giovanni solo para validación |
| `app/services/` | Caché EE, acumulados, Final/Late y composición de resultados |
| `app/trends/stats.py` | Estadística independiente de HTTP/NetCDF |
| `app/routers/boundaries.py` | GeoJSON INEGI existente, comprimido con GZip |
| `TrendForm.tsx` / `TrendPanel.tsx` | Configuraciones, resultados, copia, escala compartida y formularios |
| `SelectionMap.tsx` | React Leaflet/Geoman cliente, teselas Esri, selecciones y sincronización |
| `TrendChart.tsx` / `TrendResults.tsx` | Barras/tramado, ajuste, descriptivos, estadísticas, tabla y avisos |

## Datos y ciclo de vida

Trece grids diarios y un zonal, **4549 días continuos**, 2014-06-01–2026-11-13; desde 2025-10-01 son IMERG Late (`is_late=1`, 409 días). El zonal comparte fechas y contiene país `00`, 32 estados y 2478 municipios. Aparte, la malla mensual `imerg_mexico_monthly.nc` y `zonal_monthly.nc` (GPM_3IMERGM_07, 1998-01–2025-09) con `precipitation` y `random_error` en mm/mes.

xarray/netCDF4/Dask mantienen lectura perezosa; un bloqueo compartido serializa apertura/extracción. Se cierran handles al recargar o terminar FastAPI. Cada apertura comprueba firmas `(path, mtime_ns, ctime_ns, size, inode)`; la malla incrementa una generación. `ctime_ns` también invalida cambios del mismo tamaño con mtime restaurado. El zonal valida estructura, fechas exactas y que no se reutilice un archivo abierto sin renovar después del grid.

Un manifiesto persistente vincula SHA-256 de grids y zonal; se valida antes de aceptar un lector regional nuevo, incluso tras reiniciar o antes de su primer uso. La caché del lector incluye firma del manifiesto y generación de grid. Ausente/incompatible produce 503 solo regional. `ZONAL_MANIFEST_FILE` permite un manifiesto separado para volúmenes externos de solo lectura. El generador exige confirmación de co-generación y no sobrescribe salidas; registra una declaración del operador, no infiere científicamente el origen.

`DATA_DIR` apunta a datos incluidos o a un volumen externo de solo lectura. Publicar archivos por reemplazo atómico. No modificar un NetCDF abierto en su mismo inodo. Una publicación parcial puede dar 503 hasta completar grid/zonal; fallar el regional no rompe puntos/polígonos. Firmas y fechas no certifican equivalencia científica: conservar hashes y procedencia.

Los archivos de imagen Docker requieren rebuild/recreate; un volumen montado detecta cambios sin reinicio. No existe pipeline de adquisición.

## API

- `GET /api/v1/health`: proceso disponible, sin abrir datos.
- `GET /api/v1/datasets/precipitation?provider=local`: intervalos reales, grid y Late.
- `GET /api/v1/regions?provider=local`: catálogo NetCDF; el alternativo EE usa sus geometrías.
- `GET /api/v1/boundaries/states`: GeoJSON INEGI.
- `GET /api/v1/boundaries/municipalities/{code}`: municipios del estado, dos dígitos.
- `POST /api/v1/trend`: proveedor explícito u omitido (`local`), ubicación, rango, frecuencia y anomalías.

422: entrada/selección inválida, sin observaciones, geometría inválida o estacionalidad no elegible. 503: datos ausentes/incompatibles o proveedor sin configurar. EE también informa límites/tiempos con 429/504. Los códigos INEGI son cadenas con ceros iniciales; rutas de límites no aceptan rutas arbitrarias.

## Metodología

### Selección espacial

- **Punto local:** centro más cercano dentro del grid, coordenadas efectivas devueltas.
- **Bbox local:** centros dentro de W/S/E/N, media cos(lat), máscaras excluidas; sin intersección fraccional. Un rectángulo sin centros válidos se rechaza.
- **Polígono local:** GeoJSON Polygon/MultiPolygon válido, 2D, sin cruces de antimeridiano y hasta 10000 vértices. Cada celda pesa por fracción cubierta × cos(lat); renormalización por datos válidos. Área aproximada de celdas cubiertas con observaciones, no volumen ni área geodésica exacta.
- **Región local:** serie precalculada externa; método declarado fracción × cos(lat), `n_cells=null`. El área regional se toma del archivo.
- **EE:** punto en celda contenedora; regiones/geometrías reducidas por área de píxel. Área de polígonos/bbox: geodésica WGS84 solicitada, distinta de cobertura local observada. Límite de área configurable.

Los GeoJSON simplificados sirven mapa y EE; no sustituyen las ponderaciones precalculadas locales.

### Acumulación y Final/Late

Local suma mm/día; EE convierte tasa mm/h × días del mes × 24. Mes completo o `null`; año completo exige 12 meses completos. No se interpola, escala ni rellena con cero.

Cada fila separa `raw_value` (mm crudos), `value` (mostrado, quizá anomalía), `analysis_value` (Final elegible) y `trend_value` (ajuste). Incluye días Final/Late/válidos/esperados y calidad final/preliminary/mixed/missing.

Un mes/año con Late **no entra** en tendencia, significancia, MK, Sen ni referencia estacional. Se muestra para contexto con tramado y advertencia. `meta.n` cuenta periodos analizados Final; `displayed_periods` cuenta los mostrados. Se reportan inicio y días preliminares. La suma/media/máximo descriptivos usan periodos crudos completos, incluso si se solicitan anomalías; identifican la presencia de Late.

### Tendencias y estacionalidad

Se conserva el motor: OLS con años reales de 365.2425 días, pendiente por década, IC t de Student y p bilateral. Serie constante: pendiente/IC=0, p=1, R²=0. Menos de tres observaciones: tendencia/significancia `null`.

MK ordinario y estacional mantienen significancia propia. El `significant` superior es OLS, α=0.05. Sen usa diferencias temporales reales para no comprimir huecos.

Anomalías solo mensuales: al menos dos observaciones completas **Final** de cada mes en la selección. La media de calendario se estima con esos periodos Final; incluso el valor Late mostrado resta esa referencia, sin contaminarla. MK estacional conserva alineación enero–diciembre y ausencias.

Dos ciclos son un mínimo operativo, no suficiencia climática. No se corrige autocorrelación ni se atribuye causalidad/cambio climático.

## Frontend

La aplicación usa dos layouts raíz de Next para aislar estilos: `/` sirve la landing y `/app` el workbench. La portada adapta el diseño aportado a React: tipografía DM Sans mediante `next/font`, animación de lluvia en canvas y mapa de calor WebGL, con limpieza de listeners, observers y recursos al desmontar. Respeta `prefers-reduced-motion` y mantiene contenido alternativo sin canvas.

Los enlaces de la landing llevan a `/app`; el workbench conserva una vuelta a `/`. La separación evita que el CSS de la portada altere mapas, formularios y tablas, y que Leaflet se cargue en la portada.

Mapas importados dinámicamente con `ssr:false`, sin Leaflet en el render de servidor. Esri aporta teselas externas; encima puede dibujarse el raster de acumulado diario local (canvas reproyectado a Web Mercator). Límites estatales y municipales INEGI llevan nombres y selección destacada; municipios bajo demanda.

Geoman dibuja, edita y borra. Una figura eliminada queda vacía y no se envía una ubicación arbitraria. Entradas numéricas inválidas no llegan a Leaflet. Panes explícitos ordenan estados < municipios < selección, independientemente del orden de descarga. Los límites solo interceptan clics en modo región para no bloquear edición/borrado. Menús/coordenadas y tabla ofrecen alternativas textuales. Paneles responsive con etiquetas independientes.

A/B no comparten configuración ni resultados. Copiar usa clonación profunda. Cada resultado se asocia al objeto de configuración enviado: el render rechaza identidades distintas, sin depender de efectos diferidos. Cambiar parámetros invalida resultados; tampoco se presentan errores/esperas de otra configuración. Sincronizar solo mueve centro/zoom con tolerancia para evitar bucles.

Las escalas se comparten con unidades/frecuencia/modo de anomalías iguales e incluyen barras y ajuste. Porcentajes sobre totales crudos requieren mismo proveedor/producto/rango, cobertura completa, periodos y composición Final/Late iguales, y denominador A positivo. No se fuerza comparabilidad científica de proveedores distintos.

## Ejecución, seguridad y verificación

Se conservan Docker/Compose, usuario sin privilegios, `PORT`, CORS y URL pública API al build. Credenciales solo backend. Caché EE en memoria con TTL/LRU y agrupación de consultas idénticas; local siempre vuelve a comprobar archivos. No hay BD, caché persistente ni cola. No se despliegan servicios remotos en esta iteración.

Esta copia pública tiene historial independiente y solo incluye ejemplos de entorno sin secretos. Earth Engine, Giovanni y el asistente son integraciones opcionales. Las cuentas de servicio se mantienen fuera del repositorio y se montan de solo lectura; los tokens se suministran únicamente al backend correspondiente. El Compose completo funciona sin estas integraciones. Ver configuración actual en el README.

Verificación no visual: pytest sintético y real, unitarias Node, lint, tipos, build y auditoría npm. Incluye Late sintético, polígonos fraccionales, recarga/stale zonal, copia independiente y restricciones de comparación.

Por instrucción explícita no se abre navegador, no hay capturas y no se ejecuta Playwright. Las suites históricas del formulario anterior no acreditan el nuevo workbench; adaptación y validación de navegador pendientes. Ninguna verificación local certifica producción.

Comandos y contrato en [README.md](../README.md); hashes en [datos](../apps/api/data/imerg/README.md); Giovanni/EE en [validation.md](validation.md).

## Integración `imerg_mexico` (14-nov-2026)

- `datasets/monthly.py`: lector perezoso del producto mensual (malla + zonal), validación de unidades y eje temporal común; comparte el bloqueo NetCDF.
- `providers/local_monthly.py`: proveedor `local_monthly` para `/trend` (punto con celda válida más cercana, rectángulo por centros de celda × cos(lat), polígono por fracción de celda, región precalculada). Excluye meses parciales.
- `timeseries/cells.py`: celda **con dato** más cercana (≤ 30 km) para puntos en la costa, en diario, mensual y medidas.
- `services/precipitation.short_period_frame`: vistas diaria y semanal (lunes, solo semanas de 7 días); Late se muestra pero queda fuera de la tendencia.
- `routers/maps.py`: acumulado por celda para el raster, con caché en memoria.
- `measures/`: catálogo, métodos (SPI, Hamed-Rao, Pettitt, bootstrap por años/bloques, tendencia mínima detectable) y servicio. Las medidas diarias usan solo días Final; las mensuales, GPM_3IMERGM_07. Con confianza baja se ocultan p-valores.
- Web: `lib/measures.ts` y `lib/raster.ts` (lógica pura con pruebas Node), `MeasuresPanel` y capa raster en `SelectionMap`. La configuración del mapa y de la medida vive aparte de la del análisis para no invalidar resultados; “Copiar A → B” copia ambas.
