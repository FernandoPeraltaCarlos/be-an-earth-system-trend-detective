# Datos locales incluidos

Actualizados el 14-nov-2026 desde `imerg_mexico/data/processed` (commit `0ea794a` del proyecto origen, que publicó juntos los grids diarios 2014–2026 y su `zonal_series.nc`). Los **dieciséis** archivos se copiaron sin modificaciones y sus SHA-256 coinciden con el origen. No se ejecutó su pipeline ni se descargaron datos nuevos; el origen no se modifica.

## Malla diaria

Atributos: `GPM_3IMERGDF_07 (Final) y GPM_3IMERGDL_07 (Late, solo donde no hay Final) vía NASA Harmony`. Variable `precipitation`, `mm/day`, malla de 0.1° (183 × 319) recortada/enmascarada a México.

| Archivo | Cobertura |
|---|---|
| `imerg_mexico_daily_2014.nc` | 1-jun → 31-dic-2014 |
| `imerg_mexico_daily_2015.nc` … `_2024.nc` | años completos |
| `imerg_mexico_daily_2025.nc` | año completo; **Late desde el 1-oct** |
| `imerg_mexico_daily_2026.nc` | 1-ene → 13-nov-2026, todo Late |

**4549 días continuos**, 2014-06-01 a 2026-11-13, sin huecos. `is_late(time)`: Final=0, Late=1. **409 días Late** desde 2025-10-01: se muestran como preliminares y quedan fuera de tendencia, significancia, referencia estacional y medidas diarias. Una celda enmascarada nunca es precipitación cero.

## Series regionales diarias

`zonal_series.nc`: `region=2511` (país `00`, 32 estados, 2478 municipios), `time=4549`, mismo eje que la malla. Método declarado: fracción de celda × cos(lat), renormalizado por celdas con dato. Límites: INEGI, Marco Geoestadístico, Encuesta Intercensal 2025.

## Producto mensual

`imerg_mexico_monthly.nc`: `GPM_3IMERGM_07 (C2723754851-GES_DISC) vía NASA Harmony`, misma malla de 0.1°, **1998-01 → 2025-09** (333 meses). Variables `precipitation` y `random_error` (mm/mes), `quality_index` y `gauge_weight`.

`zonal_monthly.nc`: las mismas 2511 regiones, `precipitation` y `random_error` (mm/mes), mismo eje temporal que la malla mensual. No declara atributo de límites; la API atribuye INEGI.

Es un producto **distinto** del diario (calibrado aparte con pluviómetros GPCC; ~3–4 % más alto que la suma de los diarios). La API nunca los mezcla en una serie: el proveedor `local_monthly` y las medidas mensuales usan solo este archivo. Se cruzó con una captura real de NASA Giovanni para CDMX 2001: los 12 meses coinciden dentro del redondeo del CSV.

## SHA-256

```text
efe20a26fd86d56beb4ae45991a13f2eba042c2916f68206e5a0e133a1db56a5  imerg_mexico_daily_2014.nc
fa2e0ecab70626bdfcabb1d67476990ec093cfaae8ba30431d70a95ee50173b1  imerg_mexico_daily_2015.nc
2f11b500ad1cf753b1708e912f27666c44b2da559cc240cb558bdfb812052a86  imerg_mexico_daily_2016.nc
12f3663bec91402900993538bbca71208a9745199aa698b4d6e9ee413f1384a0  imerg_mexico_daily_2017.nc
14ac1102a39c87205edbcb11700429e05a45bdd3023f8b630c79450895a3a2d3  imerg_mexico_daily_2018.nc
641b59611bb14cf1259e11a84d1ecca0371c718bc26d10127704d08591acdefa  imerg_mexico_daily_2019.nc
6aca190194a9d10c572c09072a46d25d222d31f041cc3b6014f4b371e29e0bb9  imerg_mexico_daily_2020.nc
a4ef29a8e1e5ca0cbeaa25fc00fef44f2a3fde02c131193e608d32a54dd7cf08  imerg_mexico_daily_2021.nc
84f45b6439c5e6a80226670f73f0302a1c8612e073e98d619c9f8ba688a54162  imerg_mexico_daily_2022.nc
3e685712e73f5f464db701868772308f606140309b2147d46b1851f3e93623fb  imerg_mexico_daily_2023.nc
a909cbfcc620e88ecfc489933db61330745f58c77ce82fd859ad2c0edc3d1a3a  imerg_mexico_daily_2024.nc
fed4446ad5b42803b6fd16f2b7c5b12799b4b839c52982939f6d94481a7eb736  imerg_mexico_daily_2025.nc
1a07b2fc5a487c64796270f10661ef756d3833c188a5476cb286d189971720fd  imerg_mexico_daily_2026.nc
9e095b2dd7fe4af17feb069092abd8037950c776e050b91f578e7166da9f725b  imerg_mexico_monthly.nc
7c7bde64476f9751e9759c94576ef48f428cb156675400aef621c6c78eb9235a  zonal_monthly.nc
ab058f158d4c7d7485bbb545796cc32b725e3752513c142a3dd65ef57b56d6cf  zonal_series.nc
```

## Actualización y límites

La malla diaria se recarga al cambiar nombres, tamaño, mtime_ns, ctime_ns o inodo. `zonal_provenance.json` vincula los SHA-256 de los trece grids y del zonal diario; se regeneró con `scripts/create_zonal_manifest.py --confirm-co-generated` porque el origen publicó ambos en el mismo commit. Sin manifiesto compatible las regiones diarias devuelven 503, sin bloquear puntos/polígonos.

Los archivos mensuales no usan manifiesto: se validan estructura, unidades `mm/month` y eje temporal común entre malla y zonal. Si faltan, solo el proveedor `local_monthly` y las medidas mensuales responden 503.

Publicar malla y zonal juntos mediante reemplazo atómico. Con archivos dentro de la imagen Docker, reconstruir/recrear el contenedor. No hay adquisición en tiempo real.
