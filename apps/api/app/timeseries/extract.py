from datetime import date

import numpy as np
import pandas as pd
import xarray as xr

from app.datasets.imerg import grid_bounds
from app.datasets.zonal import region_details
from app.timeseries.cells import nearest_valid_cell


def time_window(times: pd.DatetimeIndex, start: date, end: date):
    warnings: list[str] = []
    first, last = max(pd.Timestamp(start), times[0]), min(pd.Timestamp(end), times[-1])
    if first > last:
        raise ValueError("No data overlaps the requested dates.")
    if first.date() != start or last.date() != end:
        warnings.append("Requested dates were clipped to the dataset's available range.")
    return first, last, warnings


def complete_daily(series: pd.Series, first, last, warnings: list[str]) -> pd.Series:
    daily = series.reindex(pd.date_range(first, last, freq="D"))
    daily = daily.where(np.isfinite(daily) & (daily >= 0))
    if not daily.notna().any():
        raise ValueError("No valid precipitation observations in this location and date range.")
    missing = int(daily.isna().sum())
    if missing:
        warnings.append(f"{missing} days have no observations. Gaps are not filled or treated as zero.")
    return daily


def extract(
    ds: xr.Dataset, location: dict, start: date, end: date, valid: np.ndarray | None = None
) -> tuple[pd.Series, dict, list[str]]:
    bounds = grid_bounds(ds)
    first, last, warnings = time_window(pd.DatetimeIndex(ds.time.values), start, end)
    if location["type"] == "point":
        lat, lon = location["latitude"], location["longitude"]
        if not (bounds["south"] <= lat <= bounds["north"] and bounds["west"] <= lon <= bounds["east"]):
            raise ValueError("Point is outside the available grid.")
        nearest = ds.precipitation.sel(lat=lat, lon=lon, method="nearest")
        if valid is not None:
            i, j = nearest_valid_cell(ds.lat.values, ds.lon.values, valid, lat, lon)
            da = ds.precipitation.isel(lat=i, lon=j)
            if (float(da.lat), float(da.lon)) != (float(nearest.lat), float(nearest.lon)):
                warnings.append("The nearest grid cell has no observations (sea or mask); the closest cell with data was used.")
        else:
            da = nearest
        da = da.sel(time=slice(first, last))
        selected = {"type": "point", "latitude": float(da.lat), "longitude": float(da.lon)}
        n_cells = 1
    else:
        if any(
            location[key] < bounds[key] - 1e-5 if key in ("west", "south")
            else location[key] > bounds[key] + 1e-5
            for key in bounds
        ):
            raise ValueError("Rectangle is outside the available grid.")
        da = ds.precipitation.sel(
            lat=slice(location["south"], location["north"]),
            lon=slice(location["west"], location["east"]),
            time=slice(first, last),
        )
        if not da.size:
            raise ValueError("Rectangle contains no grid-cell centers.")
        selected = location
        n_cells = int(da.notnull().any("time").sum().compute().item()) if da.sizes["time"] else 0
    da = da.where(np.isfinite(da) & (da >= 0))
    if location["type"] == "bbox":
        weights = np.cos(np.deg2rad(da.lat))
        da = da.weighted(weights).mean(("lat", "lon"), skipna=True)
    daily = complete_daily(da.compute().to_series(), first, last, warnings)
    return daily, {"location": selected, "n_cells": n_cells}, warnings


def extract_region(ds: xr.Dataset, code: str, start: date, end: date):
    details = region_details(ds, code)
    first, last, warnings = time_window(pd.DatetimeIndex(ds.time.values), start, end)
    da = ds.precipitation.sel(region=code, time=slice(first, last))
    daily = complete_daily(da.compute().to_series(), first, last, warnings)
    return daily, {
        "location": {"type": "region", **details, "method": ds.attrs["method"]},
        "n_cells": None,
    }, warnings
