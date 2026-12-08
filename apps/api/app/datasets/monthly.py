"""Local gridded products with precomputed INEGI regions: a grid file plus a zonal file.

Precipitation: IMERG Final monthly (GPM_3IMERGM_07). Independent from the daily product: the monthly
file is calibrated separately against gauges and is ~3-4 % higher than the sum of the daily files,
so the two products are never mixed in one series.
Temperature: MERRA-2 monthly (M2TMNXSLV) and daily (M2SDNXSLV) 2-m air temperature, same regions.
"""
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

import numpy as np
import pandas as pd
import xarray as xr

from app.datasets.imerg import DatasetUnavailable, file_signature, grid_bounds

GRID_FILE = "imerg_mexico_monthly.nc"
ZONAL_FILE = "zonal_monthly.nc"
PRODUCT = "GPM_3IMERGM_07"


@dataclass(frozen=True)
class ProductSpec:
    name: str
    grid_file: str
    zonal_file: str
    variables: tuple[str, ...]   # first one is the default variable
    units: str
    product: str
    daily: bool = False
    nonnegative: bool = True     # precipitation can't be negative; temperature can


PRECIPITATION_MONTHLY = ProductSpec("precipitation monthly", GRID_FILE, ZONAL_FILE, ("precipitation",),
                                    "mm/month", PRODUCT)
TEMPERATURE_MONTHLY = ProductSpec("temperature monthly", "merra2_mexico_monthly.nc", "zonal_monthly.nc", ("t2m",),
                                  "degC", "M2TMNXSLV v5.12.4", nonnegative=False)
TEMPERATURE_DAILY = ProductSpec("temperature daily", "merra2_mexico_daily.nc", "zonal_daily.nc",
                                ("t2m_max", "t2m_min", "t2m_mean"), "degC", "M2SDNXSLV v5.12.4",
                                daily=True, nonnegative=False)


class MonthlyDataset:
    """Lazy reader for a grid and its regional series; reloads when files change."""

    def __init__(self, directory: Path, lock: RLock, spec: ProductSpec = PRECIPITATION_MONTHLY):
        self.directory = directory
        self.lock = lock  # Shared with the daily readers: one NetCDF lock order.
        self.spec = spec
        self._grid: xr.Dataset | None = None
        self._zonal: xr.Dataset | None = None
        self._signature = None
        self._valid: np.ndarray | None = None

    @property
    def signature(self):
        return self._signature

    def _paths(self):
        return self.directory / self.spec.grid_file, self.directory / self.spec.zonal_file

    def available(self) -> bool:
        return all(path.is_file() for path in self._paths())

    def open(self) -> tuple[xr.Dataset, xr.Dataset]:
        with self.lock:
            grid_path, zonal_path = self._paths()
            if not self.available():
                self.close()
                raise DatasetUnavailable(f"Local {self.spec.name} files are missing "
                                         f"({self.spec.grid_file}, {self.spec.zonal_file}).")
            signature = file_signature([grid_path, zonal_path])
            if self._grid is not None and signature == self._signature:
                return self._grid, self._zonal
            self.close()
            grid = zonal = None
            try:
                grid = xr.open_dataset(grid_path, engine="netcdf4", chunks={}).sortby("lat").sortby("lon")
                zonal = xr.open_dataset(zonal_path, engine="netcdf4", chunks={})
                spec = self.spec
                for name, ds, dims in (("grid", grid, {"time", "lat", "lon"}), ("regional", zonal, {"region", "time"})):
                    for variable in spec.variables:
                        if variable not in ds or set(ds[variable].dims) != dims:
                            raise ValueError(f"Unexpected {spec.name} {name} structure.")
                        if ds[variable].attrs.get("units") != spec.units:
                            raise ValueError(f"Expected {spec.name} {name} {variable} in {spec.units}.")
                times = pd.DatetimeIndex(grid.time.values)
                stamps_ok = times.equals(times.normalize()) if spec.daily else (times.day == 1).all()
                if times.empty or times.has_duplicates or not stamps_ok:
                    raise ValueError("Expected unique daily timestamps." if spec.daily
                                     else "Expected unique first-of-month timestamps.")
                if not times.equals(pd.DatetimeIndex(zonal.time.values)):
                    raise ValueError(f"{spec.name} grid and regional time axes differ. Copy both files together.")
                for coord in ("nombre", "nivel", "cve_ent", "area_km2"):
                    zonal[coord].load()
                if file_signature([grid_path, zonal_path]) != signature:
                    raise ValueError("Monthly files changed while opening; retry.")
                self._grid, self._zonal, self._signature = grid, zonal, signature
                self._valid = None
                return grid, zonal
            except (OSError, ValueError, KeyError, AttributeError) as error:
                for ds in (grid, zonal):
                    if ds is not None:
                        ds.close()
                raise DatasetUnavailable(f"Cannot use local {self.spec.name} data: {error}") from error

    def valid_cells(self) -> np.ndarray:
        with self.lock:
            grid, _ = self.open()
            if self._valid is None:
                self._valid = grid[self.spec.variables[0]].isel(time=slice(-24, None)).notnull().any("time").values
            return self._valid

    def close(self):
        with self.lock:
            for ds in (self._grid, self._zonal):
                if ds is not None:
                    ds.close()
            self._grid = self._zonal = None
            self._signature = None
            self._valid = None


def describe_monthly(grid: xr.Dataset) -> dict:
    times = pd.DatetimeIndex(grid.time.values)
    end = (times[-1] + pd.offsets.MonthEnd(0)).date()
    return {
        "id": "precipitation", "name": "Monthly precipitation",
        "definition": "Monthly precipitation depth from the gauge-calibrated IMERG Final monthly product.",
        "source": grid.attrs.get("source", PRODUCT), "units": "mm", "original_units": "mm/month",
        "start_date": times[0].date().isoformat(), "end_date": end.isoformat(),
        "available_days": int(np.sum(times.days_in_month)),
        "available_periods": [{"start_date": times[0].date().isoformat(), "end_date": end.isoformat()}],
        "bbox": grid_bounds(grid), "resolution_deg": round(float(np.median(np.diff(grid.lat.values))), 5),
        "seasonality_available": len(times) >= 24,
        "late_from": None, "preliminary_days": 0, "final_end": end.isoformat(),
        "provider": "local_monthly", "configured": True, "product": PRODUCT, "coverage_verified": True,
        "notes": "Separate product from the daily files (about 3-4 % higher than summed daily values); never mixed with them.",
    }
