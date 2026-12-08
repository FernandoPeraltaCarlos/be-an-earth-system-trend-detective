#!/usr/bin/env python3
"""MERRA-2 monthly 2-m air temperature (M2TMNXSLV v5.12.4) -> Mexico grid + INEGI regional series.

Mirrors the IMERG monthly pipeline (imerg_mexico_monthly.nc + zonal_monthly.nc) so both
variables share the same box, the same 2511 regions (country 00, 32 states, 2478 municipalities)
and the same aggregation method.

Steps
  0. Time window defaults to the IMERG monthly time axis (1998-01 .. 2025-09), month for month.
  1. earthaccess search for M2TMNXSLV v5.12.4 granules in [--start, --end] (one global file/month).
  2. Stream (default) or download each granule and keep only T2M inside the box of the IMERG grid.
  3. K -> degC; timestamps normalized to the first of the month.
  4. Grid cells that do not touch Mexico are set to NaN (same convention as the IMERG grid).
  5. Regional series: cell fraction x cos(lat), renormalized by cells with data, using the
     INEGI polygons in data/boundaries (country = union of states). Region order, names,
     levels, parents and areas are copied from data/imerg/zonal_monthly.nc so the catalogs match.
  6. Writes merra2_mexico_monthly.nc, zonal_monthly.nc and merra2_provenance.json to --out-dir.

The grid stays at MERRA-2's native 0.5 x 0.625 deg: regridding to IMERG's 0.1 deg would invent
resolution. Small municipalities therefore often fall inside a single MERRA-2 cell.

Requires an Earthdata Login (~/.netrc or EARTHDATA_USERNAME / EARTHDATA_PASSWORD).

Examples
  python scripts/merra2_extract.py --dry-run
  python scripts/merra2_extract.py                       # stream, same months as the IMERG monthly grid
  python scripts/merra2_extract.py --cache ./merra2_raw  # download full granules instead (~52 MB each)
  python scripts/merra2_extract.py --from-dir ./merra2_raw
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

# python.org macOS builds ship without root certificates; use certifi before any HTTPS call.
if not os.environ.get("SSL_CERT_FILE"):
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass

import numpy as np
import pandas as pd
import shapely
import xarray as xr
from shapely.geometry import shape

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))
from app.timeseries.polygon import polygon_weights  # noqa: E402  same fraction-of-cell method as the API

SHORT_NAME = "M2TMNXSLV"
VERSION = "5.12.4"
VARIABLE = "T2M"
# Outer edges of the IMERG monthly grid (cell centers 14.55..32.75 N, -118.35..-86.65 E, 0.1 deg).
DEFAULT_BBOX = (-118.4, 14.5, -86.6, 32.8)  # west, south, east, north
DATA_DIR = API_DIR / "data"
REFERENCE_GRID = DATA_DIR / "imerg" / "imerg_mexico_monthly.nc"
REFERENCE_ZONAL = DATA_DIR / "imerg" / "zonal_monthly.nc"
BOUNDARIES = DATA_DIR / "boundaries"
METHOD = "fracción de celda × cos(lat)"
BOUNDARY_SOURCE = "INEGI, Marco Geoestadístico, Encuesta Intercensal 2025 (simplificado, data/boundaries)"
NAME_RE = re.compile(r"MERRA2_(\d{3})\.tavgM_2d_slv_Nx\.(\d{4})(\d{2})\.nc4$")


def log(msg: str) -> None:
    print(msg, flush=True)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def month_of(name: str) -> pd.Timestamp:
    m = NAME_RE.search(name)
    if not m:
        raise ValueError(f"Not a M2TMNXSLV file name: {name}")
    return pd.Timestamp(int(m.group(2)), int(m.group(3)), 1)


def granule_name(granule) -> str:
    return granule.data_links()[0].rsplit("/", 1)[-1]


def dedupe(items):
    """One file per month; prefer the highest stream (e.g. MERRA2_401 reprocessing over 400)."""
    best = {}
    for name, src in items:
        month, stream = month_of(name), int(NAME_RE.search(name).group(1))
        if month not in best or stream > best[month][0]:
            best[month] = (stream, name, src)
    return [(m, name, src) for m, (_, name, src) in sorted(best.items())]


def subset(src, bbox) -> xr.DataArray:
    """T2M (lat, lon) of cells whose boxes intersect bbox, from one global monthly granule."""
    west, south, east, north = bbox
    engine = None if isinstance(src, (str, Path)) else "h5netcdf"
    with xr.open_dataset(src, engine=engine, decode_times=False) as ds:
        da = ds[VARIABLE].isel(time=0, drop=True)
        dy = float(np.median(np.diff(ds.lat.values)))
        dx = float(np.median(np.diff(ds.lon.values)))
        da = da.sel(lat=slice(south - dy / 2 + 1e-9, north + dy / 2 - 1e-9),
                    lon=slice(west - dx / 2 + 1e-9, east + dx / 2 - 1e-9)).load()
    return da


def fetch_all(items, bbox, workers: int, retries: int = 4):
    def one(item):
        month, name, src = item
        for attempt in range(1, retries + 1):
            try:
                return month, name, subset(src, bbox)
            except Exception as error:  # network hiccups while streaming
                if attempt == retries:
                    raise RuntimeError(f"{name}: {error}") from error
                time.sleep(5 * attempt)

    out = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, result in enumerate(pool.map(one, items), 1):
            out.append(result)
            if i % 24 == 0 or i == len(items):
                log(f"  {i}/{len(items)} months (last: {result[0]:%Y-%m})")
    return out


def mexico_polygons():
    states = json.loads((BOUNDARIES / "estados.geojson").read_text())["features"]
    polys = {f["properties"]["CVE_ENT"]: shape(f["geometry"]) for f in states}
    for path in sorted((BOUNDARIES / "municipios").glob("*.geojson")):
        for f in json.loads(path.read_text())["features"]:
            polys[f["properties"]["CVEGEO"]] = shape(f["geometry"])
    polys["00"] = shapely.union_all(list(polys[k] for k in polys if len(k) == 2))
    return {k: shapely.make_valid(p) for k, p in polys.items()}


def build_grid(pieces) -> xr.Dataset:
    pieces = sorted(pieces, key=lambda p: p[0])
    da = xr.concat([p[2].expand_dims(time=[p[0]]) for p in pieces], dim="time")
    da = da.where(np.abs(da) < 1e14) - 273.15  # MERRA-2 fill is 1e15
    da = da.astype("float32").sortby("lat").sortby("lon")
    da.attrs = {"units": "degC", "long_name": "Temperatura media mensual del aire a 2 m (MERRA-2)",
                "source_variable": VARIABLE}
    ds = xr.Dataset({"t2m": da})
    ds["lat"] = ds.lat.astype("float32")
    ds["lon"] = ds.lon.astype("float32")
    return ds


def mask_to_mexico(ds: xr.Dataset, country) -> np.ndarray:
    lat, lon = ds.lat.values.astype(float), ds.lon.values.astype(float)
    ii, jj, _ = polygon_weights(country, lat, lon)
    mask = np.zeros((len(lat), len(lon)), dtype=bool)
    mask[ii, jj] = True
    ds["t2m"] = ds.t2m.where(xr.DataArray(mask, dims=("lat", "lon")))
    ds.t2m.attrs.update({"units": "degC", "long_name": "Temperatura media mensual del aire a 2 m (MERRA-2)",
                         "source_variable": VARIABLE})
    return mask


def build_zonal(ds: xr.Dataset, polys) -> xr.Dataset:
    ref = xr.open_dataset(REFERENCE_ZONAL)
    codes = ref.region.values.astype(str)
    missing = [c for c in codes if c not in polys]
    if missing:
        raise SystemExit(f"{len(missing)} reference regions lack a polygon, e.g. {missing[:5]}")
    lat, lon = ds.lat.values.astype(float), ds.lon.values.astype(float)
    data = ds.t2m.values  # (time, lat, lon), small
    coslat = np.cos(np.deg2rad(lat))
    series = np.full((len(codes), ds.sizes["time"]), np.nan, dtype="float32")
    n_cells = np.zeros(len(codes), dtype="int32")
    for k, code in enumerate(codes):
        ii, jj, frac = polygon_weights(polys[code], lat, lon)
        if not len(ii):
            continue
        w = frac * coslat[ii]
        vals = data[:, ii, jj]  # (time, cells)
        ok = np.isfinite(vals)
        wsum = (ok * w).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            series[k] = np.where(wsum > 0, np.nansum(vals * w, axis=1) / wsum, np.nan)
        n_cells[k] = len(ii)
    out = xr.Dataset(
        {"t2m": (("region", "time"), series, {"units": "degC"}),
         "n_cells": (("region",), n_cells, {"long_name": "Celdas MERRA-2 que tocan la región"})},
        coords={"region": codes, "time": ds.time.values,
                **{c: ("region", ref[c].values) for c in ("nombre", "nivel", "cve_ent", "area_km2")}},
    )
    out.attrs = {"method": METHOD, "boundaries": BOUNDARY_SOURCE,
                 "note": "Renormalizado por celdas con dato. Malla nativa MERRA-2 0.5° × 0.625°."}
    ref.close()
    return out


def report(grid: xr.Dataset, zonal: xr.Dataset, start, end) -> None:
    expected = pd.date_range(start, end, freq="MS")
    got = pd.DatetimeIndex(grid.time.values)
    missing = expected.difference(got)
    log("\n--- checks ---")
    log(f"months: {len(got)} / {len(expected)} ({got.min():%Y-%m} .. {got.max():%Y-%m}); "
        f"grid {grid.sizes['lat']} x {grid.sizes['lon']}, valid cells {int(grid.t2m.isel(time=0).notnull().sum())}")
    with xr.open_dataset(REFERENCE_GRID) as ref:
        same = got.equals(pd.DatetimeIndex(ref.time.values))
    log(f"time axis identical to IMERG monthly: {same}")
    if len(missing):
        log(f"WARNING missing months: {', '.join(f'{m:%Y-%m}' for m in missing)}")
    t = zonal.t2m
    log(f"regions: {zonal.sizes['region']}, all-NaN regions: {int(t.isnull().all('time').sum())}, "
        f"min cells/region: {int(zonal.n_cells.min())}")
    log(f"grid range: {float(grid.t2m.min()):.1f} .. {float(grid.t2m.max()):.1f} degC")
    for code in ("00", "09", "19", "26", "23"):
        s = t.sel(region=code).to_series()
        log(f"  {code} {str(zonal.nombre.sel(region=code).values):22s} mean {s.mean():5.1f}  "
            f"min-month {s.groupby(s.index.month).mean().idxmin():2d}  max-month {s.groupby(s.index.month).mean().idxmax():2d}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", help="YYYY-MM; default: first month of the IMERG monthly grid")
    ap.add_argument("--end", help="YYYY-MM; default: last month of the IMERG monthly grid")
    ap.add_argument("--bbox", nargs=4, type=float, metavar=("W", "S", "E", "N"), default=DEFAULT_BBOX)
    ap.add_argument("--out-dir", type=Path, default=DATA_DIR / "merra2")
    ap.add_argument("--cache", help="download full granules here instead of streaming")
    ap.add_argument("--from-dir", help="build from already-downloaded .nc4 granules (no earthaccess)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--auth", default="all", choices=["all", "environment", "netrc", "interactive"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    with xr.open_dataset(REFERENCE_GRID) as ref:
        imerg_times = pd.DatetimeIndex(ref.time.values)
    start = pd.Timestamp(args.start + "-01") if args.start else imerg_times[0]
    end = pd.Timestamp(args.end + "-01") if args.end else imerg_times[-1]
    bbox = tuple(args.bbox)
    access = "local files"

    if args.from_dir:
        files = sorted(Path(args.from_dir).glob("MERRA2_*.tavgM_2d_slv_Nx.*.nc4"))
        items = dedupe([(f.name, str(f)) for f in files])
    else:
        import earthaccess
        auth = earthaccess.login(strategy=args.auth, persist=True)
        if not getattr(auth, "authenticated", True):
            raise SystemExit("Earthdata login failed.")
        t_end = end + pd.offsets.MonthEnd(0)
        granules = earthaccess.search_data(short_name=SHORT_NAME, version=VERSION,
                                           temporal=(f"{start:%Y-%m-%d}", f"{t_end:%Y-%m-%d}"), count=-1)
        if args.dry_run:
            items = dedupe([(granule_name(g), None) for g in granules])
        elif args.cache:
            Path(args.cache).mkdir(parents=True, exist_ok=True)
            paths = earthaccess.download(granules, args.cache)
            items, access = dedupe([(Path(p).name, str(p)) for p in paths]), "earthaccess.download"
        else:
            files = earthaccess.open(granules)
            items, access = dedupe([(granule_name(g), f) for g, f in zip(granules, files)]), "earthaccess.open (streaming)"
    items = [it for it in items if start <= it[0] <= end]
    expected = pd.date_range(start, end, freq="MS")
    log(f"{len(items)} granules for {len(expected)} months ({start:%Y-%m}..{end:%Y-%m})")
    if items:
        log(f"first {items[0][1]}  last {items[-1][1]}")
    if args.dry_run or not items:
        return

    log(f"reading {VARIABLE} inside {bbox} via {access}")
    pieces = fetch_all(items, bbox, args.workers)
    grid = build_grid(pieces)
    polys = mexico_polygons()
    mask_to_mexico(grid, polys["00"])
    grid.attrs = {
        "title": "Temperatura del aire a 2 m MERRA-2 mensual recortada a México",
        "source": f"{SHORT_NAME} v{VERSION} (MERRA-2 tavgM_2d_slv_Nx) vía NASA GES DISC (earthaccess)",
        "bbox_west_south_east_north": list(map(float, bbox)),
        "note": "T2M en K convertido a °C. Celdas que no tocan México = NaN. Malla nativa 0.5° × 0.625°.",
    }
    zonal = build_zonal(grid, polys)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    grid_path = args.out_dir / "merra2_mexico_monthly.nc"
    zonal_path = args.out_dir / "zonal_monthly.nc"
    grid.to_netcdf(grid_path, encoding={"t2m": {"zlib": True, "complevel": 4}})
    zonal.to_netcdf(zonal_path, encoding={"t2m": {"zlib": True, "complevel": 4}})
    provenance = {
        "version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "product": {"short_name": SHORT_NAME, "version": VERSION, "variable": VARIABLE},
        "access": access, "window": [f"{start:%Y-%m}", f"{end:%Y-%m}"], "bbox": list(map(float, bbox)),
        "granules": [name for _, name, _ in sorted(items)],
        "zonal": {"method": METHOD, "boundaries": BOUNDARY_SOURCE,
                  "region_catalog_from": "data/imerg/zonal_monthly.nc", "regions": int(zonal.sizes["region"])},
        "files": {grid_path.name: sha256(grid_path), zonal_path.name: sha256(zonal_path)},
    }
    (args.out_dir / "merra2_provenance.json").write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n")
    report(grid, zonal, start, end)
    log(f"\nwrote {grid_path}, {zonal_path}, merra2_provenance.json")


if __name__ == "__main__":
    sys.exit(main())
