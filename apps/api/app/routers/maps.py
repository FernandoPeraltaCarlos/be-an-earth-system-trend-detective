"""Accumulated precipitation raster for the map (local daily product)."""
from collections import OrderedDict
from datetime import date
from threading import Lock

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request

from app.datasets.imerg import late_flags

router = APIRouter()
_cache: OrderedDict = OrderedDict()
_cache_lock = Lock()
_CACHE_SIZE = 16


def last_complete_month(last: pd.Timestamp) -> tuple[date, date]:
    """Latest calendar month fully covered by the data (default map period)."""
    month_end = last + pd.offsets.MonthEnd(0)
    if month_end != last:
        month_end = last.replace(day=1) - pd.Timedelta(days=1)
    return month_end.replace(day=1).date(), month_end.date()


@router.get("/map/precipitation")
def precipitation_map(request: Request, start: date | None = None, end: date | None = None,
                      step: int = Query(1, ge=1, le=10)) -> dict:
    if (start is None) != (end is None):
        raise HTTPException(422, "Provide both start and end, or neither for the latest complete month.")
    if start is not None and start > end:
        raise HTTPException(422, "Start date must not be after end date.")
    store = request.app.state.dataset
    with store.lock:
        ds = store.open()
        if start is None:
            start, end = last_complete_month(pd.Timestamp(ds.time.values[-1]))
        key = (store.generation, start, end, step)
        with _cache_lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
        times = pd.DatetimeIndex(ds.time.values)
        first, last = max(pd.Timestamp(start), times[0]), min(pd.Timestamp(end), times[-1])
        if first > last:
            raise HTTPException(422, "No local daily data overlaps the requested dates.")
        window = ds.precipitation.sel(time=slice(first, last))
        observed = pd.DatetimeIndex(window.time.values)
        accumulated = window.where(window >= 0).sum("time", min_count=1)
        accumulated = accumulated.isel(lat=slice(None, None, step), lon=slice(None, None, step)).compute()
        flags = late_flags(ds).loc[first:last]
    values = accumulated.values
    z = np.where(np.isfinite(values), np.round(values, 1), np.nan)
    finite = z[np.isfinite(z)]
    expected = (last - first).days + 1
    result = {
        "lat": np.round(accumulated.lat.values.astype(float), 3).tolist(),
        "lon": np.round(accumulated.lon.values.astype(float), 3).tolist(),
        "z": [[None if np.isnan(v) else float(v) for v in row] for row in z],
        "start_date": first.date(), "end_date": last.date(),
        "requested_start": start, "requested_end": end,
        "days": len(observed), "missing_days": expected - len(observed),
        "late_days": int(flags.sum()), "late_from": flags.index[flags][0].date() if flags.any() else None,
        "p98_mm": float(np.percentile(finite, 98)) if finite.size else None,
        "max_mm": float(finite.max()) if finite.size else None,
        "units": "mm", "product": "GPM_3IMERGDF_07 + GPM_3IMERGDL_07" if flags.any() else "GPM_3IMERGDF_07",
        "step": step,
    }
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return result


TEMPERATURE_STATS = {"mean": "t2m_mean", "max": "t2m_max", "min": "t2m_min"}


@router.get("/map/temperature")
def temperature_map(request: Request, start: date | None = None, end: date | None = None,
                    stat: str = Query("mean", pattern="^(mean|max|min)$")) -> dict:
    """Average daily 2-m temperature (mean, max or min) per MERRA-2 cell over a date range (daily product)."""
    if (start is None) != (end is None):
        raise HTTPException(422, "Provide both start and end, or neither for the latest complete month.")
    if start is not None and start > end:
        raise HTTPException(422, "Start date must not be after end date.")
    store = request.app.state.temperature_daily
    with store.lock:
        grid, _ = store.open()
        times = pd.DatetimeIndex(grid.time.values)
        if start is None:
            start, end = last_complete_month(times[-1])
        key = ("temperature", store.signature, start, end, stat)
        with _cache_lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
        first, last = max(pd.Timestamp(start), times[0]), min(pd.Timestamp(end), times[-1])
        if first > last:
            raise HTTPException(422, f"Daily temperature covers {times[0].date()} to {times[-1].date()}.")
        window = grid[TEMPERATURE_STATS[stat]].sel(time=slice(first, last))
        observed = int(window.sizes["time"])
        mean = window.mean("time").compute()
    values = mean.values
    z = np.where(np.isfinite(values), np.round(values, 1), np.nan)
    finite = z[np.isfinite(z)]
    result = {
        "lat": np.round(mean.lat.values.astype(float), 3).tolist(),
        "lon": np.round(mean.lon.values.astype(float), 3).tolist(),
        "z": [[None if np.isnan(v) else float(v) for v in row] for row in z],
        "start_date": first.date(), "end_date": last.date(), "requested_start": start, "requested_end": end,
        "days": observed, "missing_days": (last - first).days + 1 - observed, "late_days": 0, "late_from": None,
        "p2": float(np.percentile(finite, 2)) if finite.size else None,
        "p98": float(np.percentile(finite, 98)) if finite.size else None,
        "units": "°C", "stat": stat, "product": "MERRA-2 M2SDNXSLV v5.12.4", "resolution_deg": [0.5, 0.625],
    }
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return result
