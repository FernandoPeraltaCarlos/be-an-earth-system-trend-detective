#!/usr/bin/env python3
"""MERRA-2 daily 2-m temperature statistics (M2SDNXSLV v5.12.4) -> Mexico grid + INEGI regions.

Companion of merra2_extract.py (monthly). Keeps T2MMAX, T2MMIN and T2MMEAN (K -> degC) for the
same box, mask, regions and aggregation method. The default window is the IMERG daily *Final*
days (2014-06-01 .. last Final day), day for day, so heat and rain can be paired.

Each M2SDNXSLV granule stores every variable as one global chunk, so streaming saves nothing:
granules are downloaded in batches to --cache, cropped, and deleted (unless --keep-raw).

  python scripts/merra2_daily_extract.py --dry-run
  python scripts/merra2_daily_extract.py --cache /path/to/empty/dir
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from merra2_extract import (  # noqa: E402  (also sets SSL_CERT_FILE and sys.path)
    BOUNDARY_SOURCE, DATA_DIR, DEFAULT_BBOX, METHOD, REFERENCE_ZONAL, log, mexico_polygons, polygon_weights, sha256,
)

SHORT_NAME = "M2SDNXSLV"
VERSION = "5.12.4"
VARIABLES = {"T2MMAX": ("t2m_max", "Temperatura máxima diaria del aire a 2 m"),
             "T2MMIN": ("t2m_min", "Temperatura mínima diaria del aire a 2 m"),
             "T2MMEAN": ("t2m_mean", "Temperatura media diaria del aire a 2 m")}
NAME_RE = re.compile(r"MERRA2_(\d{3})\.statD_2d_slv_Nx\.(\d{8})\.nc4$")
IMERG_DIR = DATA_DIR / "imerg"


def day_of(name: str) -> pd.Timestamp:
    m = NAME_RE.search(name)
    if not m:
        raise ValueError(f"Not a M2SDNXSLV file name: {name}")
    return pd.Timestamp(m.group(2))


def imerg_final_days() -> pd.DatetimeIndex:
    days = []
    for path in sorted(IMERG_DIR.glob("imerg_mexico_daily_*.nc")):
        with xr.open_dataset(path, engine="netcdf4") as ds:  # only the time axis and flags are read
            times = pd.DatetimeIndex(ds.time.values)
            late = ds.is_late.values.astype(bool) if "is_late" in ds else np.zeros(len(times), bool)
        days.append(times[~late])
    return days[0].append(days[1:]).sort_values()


def subset(path: Path, bbox) -> dict[str, np.ndarray]:
    west, south, east, north = bbox
    with xr.open_dataset(path, decode_times=False) as ds:
        dy = float(np.median(np.diff(ds.lat.values)))
        dx = float(np.median(np.diff(ds.lon.values)))
        sub = ds[list(VARIABLES)].isel(time=0, drop=True).sel(
            lat=slice(south - dy / 2 + 1e-9, north + dy / 2 - 1e-9),
            lon=slice(west - dx / 2 + 1e-9, east + dx / 2 - 1e-9)).load()
    return sub


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", help="YYYY-MM-DD; default: first IMERG Final day")
    ap.add_argument("--end", help="YYYY-MM-DD; default: last IMERG Final day")
    ap.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX)
    ap.add_argument("--cache", type=Path, help="empty folder for raw granules (required unless --dry-run)")
    ap.add_argument("--out-dir", type=Path, default=DATA_DIR / "merra2")
    ap.add_argument("--batch", type=int, default=250)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--keep-raw", action="store_true")
    ap.add_argument("--auth", default="all", choices=["all", "environment", "netrc", "interactive"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    final = imerg_final_days()
    start = pd.Timestamp(args.start) if args.start else final[0]
    end = pd.Timestamp(args.end) if args.end else final[-1]
    expected = pd.date_range(start, end, freq="D")
    bbox = tuple(args.bbox)

    import earthaccess
    earthaccess.login(strategy=args.auth, persist=True)
    granules = earthaccess.search_data(short_name=SHORT_NAME, version=VERSION,
                                       temporal=(f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}"), count=-1)
    best = {}
    for g in granules:  # one file per day, highest stream wins (MERRA2_401 reprocessing)
        name = g.data_links()[0].rsplit("/", 1)[-1]
        day, stream = day_of(name), int(NAME_RE.search(name).group(1))
        if start <= day <= end and (day not in best or stream > best[day][0]):
            best[day] = (stream, name, g)
    days = sorted(best)
    log(f"{len(days)} granules for {len(expected)} days ({start:%Y-%m-%d}..{end:%Y-%m-%d})")
    if args.dry_run or not days:
        return
    if args.cache is None:
        ap.error("--cache is required to download")
    args.cache.mkdir(parents=True, exist_ok=True)

    pieces = {}
    for b in range(0, len(days), args.batch):
        chunk = days[b:b + args.batch]
        paths = earthaccess.download([best[d][2] for d in chunk], str(args.cache), threads=args.threads,
                                     show_progress=False)
        by_name = {Path(p).name: Path(p) for p in paths}
        for d in chunk:
            path = by_name.get(best[d][1]) or args.cache / best[d][1]
            pieces[d] = subset(path, bbox)
            if not args.keep_raw:
                path.unlink(missing_ok=True)
        log(f"  {min(b + args.batch, len(days))}/{len(days)} days (last: {chunk[-1]:%Y-%m-%d})")

    grid = xr.concat([pieces[d].expand_dims(time=[d]) for d in days], dim="time").sortby("lat").sortby("lon")
    grid = grid.assign_coords(lat=grid.lat.astype("float32"), lon=grid.lon.astype("float32"))
    polys = mexico_polygons()
    lat, lon = grid.lat.values.astype(float), grid.lon.values.astype(float)
    ii, jj, _ = polygon_weights(polys["00"], lat, lon)
    mask = np.zeros((len(lat), len(lon)), dtype=bool)
    mask[ii, jj] = True
    out = xr.Dataset(coords={"time": grid.time.values, "lat": grid.lat, "lon": grid.lon})
    for src, (name, long_name) in VARIABLES.items():
        da = grid[src].where(np.abs(grid[src]) < 1e14) - 273.15
        out[name] = da.where(xr.DataArray(mask, dims=("lat", "lon"))).astype("float32")
        out[name].attrs = {"units": "degC", "long_name": f"{long_name} (MERRA-2)", "source_variable": src}
    out.attrs = {"title": "Temperatura diaria a 2 m MERRA-2 (máx/mín/media) recortada a México",
                 "source": f"{SHORT_NAME} v{VERSION} (MERRA-2 statD_2d_slv_Nx) vía NASA GES DISC (earthaccess)",
                 "bbox_west_south_east_north": list(map(float, bbox)),
                 "note": "K convertido a °C. Celdas que no tocan México = NaN. Malla nativa 0.5° × 0.625°. "
                         "Días = días IMERG Final."}

    # Regions: sparse (region x cell) weight matrix, applied to every day at once.
    ref = xr.open_dataset(REFERENCE_ZONAL)
    codes = ref.region.values.astype(str)
    coslat = np.cos(np.deg2rad(lat))
    flat = np.ravel_multi_index((ii, jj), mask.shape)
    weights = np.zeros((len(codes), len(flat)))
    col = {cell: k for k, cell in enumerate(flat)}
    n_cells = np.zeros(len(codes), dtype="int32")
    for r, code in enumerate(codes):
        ri, rj, frac = polygon_weights(polys[code], lat, lon)
        for i, j, f in zip(ri, rj, frac):
            weights[r, col[np.ravel_multi_index((i, j), mask.shape)]] += f * coslat[i]
        n_cells[r] = len(ri)
    weights /= weights.sum(axis=1, keepdims=True)
    zonal = xr.Dataset(coords={"region": codes, "time": out.time.values,
                               **{c: ("region", ref[c].values) for c in ("nombre", "nivel", "cve_ent", "area_km2")}})
    for name in ("t2m_max", "t2m_min", "t2m_mean"):
        cells = out[name].values.reshape(len(days), -1)[:, flat]  # (time, cells)
        if np.isnan(cells).any():
            raise SystemExit(f"{name}: missing values inside Mexico; the region weights assume a complete field.")
        zonal[name] = (("region", "time"), (weights @ cells.T).astype("float32"), {"units": "degC"})
    zonal["n_cells"] = ("region", n_cells)
    zonal.attrs = {"method": METHOD, "boundaries": BOUNDARY_SOURCE,
                   "note": "Malla nativa MERRA-2 0.5° × 0.625°. Días = días IMERG Final."}
    ref.close()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    grid_path, zonal_path = args.out_dir / "merra2_mexico_daily.nc", args.out_dir / "zonal_daily.nc"
    enc = {"zlib": True, "complevel": 4}
    out.to_netcdf(grid_path, encoding={v: enc for v in out.data_vars})
    zonal.to_netcdf(zonal_path, encoding={v: enc for v in ("t2m_max", "t2m_min", "t2m_mean")})
    (args.out_dir / "merra2_daily_provenance.json").write_text(json.dumps({
        "version": 1, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "product": {"short_name": SHORT_NAME, "version": VERSION, "variables": list(VARIABLES)},
        "window": [f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}"], "bbox": list(map(float, bbox)),
        "granules": [best[d][1] for d in days],
        "zonal": {"method": METHOD, "boundaries": BOUNDARY_SOURCE, "regions": len(codes),
                  "region_catalog_from": "data/imerg/zonal_monthly.nc"},
        "files": {grid_path.name: sha256(grid_path), zonal_path.name: sha256(zonal_path)},
    }, indent=2, ensure_ascii=False) + "\n")

    got = pd.DatetimeIndex(out.time.values)
    log("\n--- checks ---")
    log(f"days: {len(got)} / {len(expected)}; identical to IMERG Final days: "
        f"{got.equals(final[(final >= start) & (final <= end)])}")
    missing = expected.difference(got)
    if len(missing):
        log(f"WARNING missing days: {len(missing)}, e.g. {[str(d.date()) for d in missing[:10]]}")
    bad = int((out.t2m_max < out.t2m_min).sum())
    log(f"cells with Tmax < Tmin: {bad}; range Tmax {float(out.t2m_max.min()):.1f}..{float(out.t2m_max.max()):.1f}, "
        f"Tmin {float(out.t2m_min.min()):.1f}..{float(out.t2m_min.max()):.1f} degC")
    for code in ("00", "09", "19", "26"):
        s = zonal.sel(region=code)
        log(f"  {code} {str(s.nombre.values):18s} Tmax {float(s.t2m_max.mean()):5.1f}  "
            f"Tmin {float(s.t2m_min.mean()):5.1f}  days Tmax>35: {int((s.t2m_max > 35).sum())}")
    log(f"\nwrote {grid_path}, {zonal_path}")


if __name__ == "__main__":
    sys.exit(main())
