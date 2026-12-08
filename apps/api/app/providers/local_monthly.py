"""Local IMERG Final monthly provider (GPM_3IMERGM_07, 1998 onward), read from bundled NetCDF."""
from datetime import date

import numpy as np
import pandas as pd
import xarray as xr

from app.datasets.imerg import grid_bounds
from app.datasets.monthly import PRODUCT, MonthlyDataset
from app.datasets.zonal import region_details
from app.polygons import enforce_polygon_limit, normalized_polygon
from app.providers.base import MonthlyData
from app.timeseries.cells import KM_PER_DEG, nearest_valid_cell
from app.timeseries.polygon import polygon_weights


def weighted_mean(data: xr.DataArray, weights: np.ndarray, nonnegative: bool = True) -> pd.Series:
    """Weighted spatial mean renormalized by the cells with data in each time step."""
    values = data.values
    ok = np.isfinite(values) & (values >= 0) if nonnegative else np.isfinite(values)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = (np.where(ok, values, 0) * weights).sum((1, 2)) / (ok * weights).sum((1, 2))
    return pd.Series(mean, index=pd.DatetimeIndex(data.time.values))


def monthly_place_series(store: MonthlyDataset, location: dict, maximum: float,
                         variable: str | None = None) -> tuple[pd.Series, dict, list[str]]:
    """Full series of a local gridded product (monthly precipitation by default; also MERRA-2
    temperature) for a point, rectangle, polygon or INEGI region."""
    warnings: list[str] = []
    variable = variable or store.spec.variables[0]
    nonnegative = store.spec.nonnegative
    with store.lock:
        grid, zonal = store.open()
        kind = location["type"]
        if kind == "region":
            code = location["code"]
            details = region_details(zonal, code)
            if variable not in zonal:
                raise ValueError(f"Regional file has no {variable}.")
            series = zonal[variable].sel(region=code).compute().to_series()
            spatial = {"location": {"type": "region", **details, "method": zonal.attrs.get("method", "")}, "n_cells": None}
        else:
            da = grid[variable]
            bounds = grid_bounds(grid)
            lat, lon = grid.lat.values, grid.lon.values
            if kind == "point":
                if not (bounds["south"] <= location["latitude"] <= bounds["north"]
                        and bounds["west"] <= location["longitude"] <= bounds["east"]):
                    raise ValueError("Point is outside the available grid.")
                i, j = nearest_valid_cell(lat, lon, store.valid_cells(), location["latitude"], location["longitude"])
                cell = da.isel(lat=i, lon=j)
                series = cell.compute().to_series()
                spatial = {"location": {"type": "point", "latitude": float(cell.lat), "longitude": float(cell.lon)}, "n_cells": 1}
            else:
                if kind == "bbox":
                    # Same rule as the daily rectangle: cell centers inside, cosine-latitude weights.
                    inside = (lat >= location["south"]) & (lat <= location["north"])
                    ii, jj = np.nonzero(inside[:, None] & ((lon >= location["west"]) & (lon <= location["east"]))[None, :])
                    fractions = np.ones(len(ii))
                    if not len(ii):
                        raise ValueError("Rectangle contains no grid-cell centers.")
                else:
                    polygon = normalized_polygon(location["geometry"])
                    enforce_polygon_limit(polygon, maximum)
                    ii, jj, fractions = polygon_weights(polygon, lat, lon)
                    if not len(ii):
                        raise ValueError("Polygon is outside the local data grid.")
                i0, i1, j0, j1 = ii.min(), ii.max() + 1, jj.min(), jj.max() + 1
                window = da.isel(lat=slice(i0, i1), lon=slice(j0, j1)).compute()
                weights = np.zeros((i1 - i0, j1 - j0))
                weights[ii - i0, jj - j0] = fractions * np.cos(np.deg2rad(lat[ii]))
                has_data = np.isfinite(window.values).any(0)
                if not (weights * has_data).sum():
                    raise ValueError("Selection has no local monthly observations.")
                series = weighted_mean(window, weights[None, :, :], nonnegative)
                dy, dx = float(np.median(np.diff(lat))), float(np.median(np.diff(lon)))
                spatial = {"location": location, "n_cells": int(((weights > 0) & has_data).sum()),
                           "area_km2": float((weights * has_data).sum() * dx * dy * KM_PER_DEG ** 2),
                           "area_basis": "Approximate area of covered grid cells with observations (cosine latitude)"}
    series = series.astype(float)
    valid = np.isfinite(series) & (series >= 0) if nonnegative else np.isfinite(series)
    return series.where(valid), spatial, warnings


class LocalMonthlyProvider:
    def __init__(self, store: MonthlyDataset, maximum=10_000_000):
        self.store, self.maximum = store, maximum

    def query(self, location: dict, start: date, end: date) -> MonthlyData:
        series, spatial, warnings = monthly_place_series(self.store, location, self.maximum)
        times = series.index
        first = max(pd.Timestamp(start), times[0])
        last = min(pd.Timestamp(end), times[-1] + pd.offsets.MonthEnd(0))
        if first > last:
            raise ValueError("No data overlaps the requested dates.")
        if first.date() != start or last.date() != end:
            warnings.append("Requested dates were clipped to the dataset's available range.")
        index = pd.date_range(first.replace(day=1), last.replace(day=1), freq="MS")
        complete = np.asarray([stamp >= first and stamp + pd.offsets.MonthEnd(0) <= last for stamp in index])
        values = series.reindex(index).where(complete)
        if not values.notna().any():
            raise ValueError("No complete monthly observations in this location and date range.")
        if not complete.all():
            warnings.append("Months only partly inside the requested dates are excluded; monthly totals cannot be split.")
        days = np.where(values.notna(), index.days_in_month, 0)
        frame = pd.DataFrame({
            "value": values, "analysis_value": values, "valid_days": days, "final_days": days,
            "late_days": 0, "expected_days": index.days_in_month,
        }, index=index)
        with self.store.lock:
            grid, zonal = self.store.open()
            source = grid.attrs.get("source", PRODUCT)
            if location["type"] == "region":
                source += f"; {zonal.attrs.get('boundaries', 'INEGI')}"
        warnings.append("Local monthly GPM_3IMERGM_07 is gauge-calibrated separately and is not mixed with the daily files.")
        return MonthlyData(frame, source, PRODUCT, "local_monthly", spatial,
                           first.date(), last.date(), warnings, "mm/month")
