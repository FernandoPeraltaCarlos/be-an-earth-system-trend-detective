"""Fraction-of-cell weighting adapted from the supplied data example."""
import numpy as np
import shapely
import xarray as xr

from app.polygons import normalized_polygon, enforce_polygon_limit
from app.timeseries.extract import complete_daily, time_window
import pandas as pd

KM_PER_DEG = 111.195


def polygon_weights(polygon, lat, lon):
    dy, dx = float(np.median(np.diff(lat))), float(np.median(np.diff(lon)))
    w, s, e, n = polygon.bounds
    i0, i1 = np.searchsorted(lat, [s - dy / 2, n + dy / 2])
    j0, j1 = np.searchsorted(lon, [w - dx / 2, e + dx / 2])
    jj, ii = np.meshgrid(np.arange(j0, j1), np.arange(i0, i1))
    ii, jj = ii.ravel(), jj.ravel()
    if not len(ii):
        return ii, jj, np.array([])
    boxes = shapely.box(lon[jj] - dx / 2, lat[ii] - dy / 2, lon[jj] + dx / 2, lat[ii] + dy / 2)
    hit = shapely.intersects(polygon, boxes)
    ii, jj, boxes = ii[hit], jj[hit], boxes[hit]
    fractions = np.ones(len(boxes))
    edge = ~shapely.contains_properly(polygon, boxes)
    fractions[edge] = shapely.area(shapely.intersection(boxes[edge], polygon)) / (dx * dy)
    keep = fractions > 1e-6
    return ii[keep], jj[keep], np.clip(fractions[keep], 0, 1)


def extract_polygon(ds, location, start, end, maximum):
    polygon = normalized_polygon(location["geometry"])
    enforce_polygon_limit(polygon, maximum)
    ii, jj, fractions = polygon_weights(polygon, ds.lat.values, ds.lon.values)
    if not len(ii):
        raise ValueError("Polygon is outside the local data grid.")
    first, last, warnings = time_window(pd.DatetimeIndex(ds.time.values), start, end)
    i0, i1, j0, j1 = ii.min(), ii.max() + 1, jj.min(), jj.max() + 1
    data = ds.precipitation.isel(lat=slice(i0, i1), lon=slice(j0, j1)).sel(time=slice(first, last))
    data = data.where(np.isfinite(data) & (data >= 0))
    weights = np.zeros((i1 - i0, j1 - j0))
    weights[ii - i0, jj - j0] = fractions * np.cos(np.deg2rad(ds.lat.values[ii]))
    weights = xr.DataArray(weights, coords={"lat": data.lat, "lon": data.lon}, dims=("lat", "lon"))
    has_data = data.notnull().any("time").compute()
    valid_weight = float(weights.where(has_data, 0).sum())
    if valid_weight == 0:
        raise ValueError("Polygon has no local precipitation observations.")
    series = data.weighted(weights).mean(("lat", "lon")).compute().to_series()
    daily = complete_daily(series, first, last, warnings)
    dy = float(np.median(np.diff(ds.lat.values)))
    dx = float(np.median(np.diff(ds.lon.values)))
    return daily, {
        "location": location, "n_cells": int(((weights > 0) & has_data).sum()),
        "area_km2": valid_weight * dx * dy * KM_PER_DEG**2,
        "area_basis": "Approximate area of fractionally covered grid cells with observations (cosine latitude)",
    }, warnings
