from pathlib import Path
from threading import RLock

import numpy as np
import pandas as pd
import xarray as xr

from app.timeseries.aggregate import aggregate, supports_seasonality


class DatasetUnavailable(RuntimeError):
    pass


def file_signature(paths) -> tuple:
    return tuple((str(path), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
                 for path in paths for stat in [path.stat()])


def late_flags(ds: xr.Dataset) -> pd.Series:
    values = ds.is_late.values.astype(bool) if "is_late" in ds else np.zeros(ds.sizes["time"], dtype=bool)
    return pd.Series(values, index=pd.DatetimeIndex(ds.time.values))


def final_end(ds: xr.Dataset) -> pd.Timestamp | None:
    """Last IMERG Final day. Series and statistics stop here; later (Late) days are for maps only.
    It advances by itself when Final files replace Late ones."""
    flags = late_flags(ds)
    final = flags.index[~flags.values]
    return final[-1] if len(final) else None


LATE_BIAS = ("Preliminary IMERG Late overestimates rainfall amounts by ~18% regionally and the bias "
             "cannot be corrected (validated against Final, Oct 2023–Sep 2025).")


class ImergDataset:
    """Reload changed local files under the same lock used by all NetCDF readers."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.lock = RLock()
        self._dataset: xr.Dataset | None = None
        self._signature = None
        self.generation = 0
        self._valid: tuple[int, np.ndarray] | None = None

    @property
    def signature(self):
        return self._signature

    def open(self) -> xr.Dataset:
        with self.lock:
            files = sorted(self.directory.glob("imerg_mexico_daily_*.nc"))
            if not files:
                self.close()
                raise DatasetUnavailable("No local precipitation files found. Check DATA_DIR.")
            signature = file_signature(files)
            if self._dataset is not None and signature == self._signature:
                return self._dataset
            self.close()
            ds = None
            try:
                ds = xr.open_mfdataset(files, combine="by_coords", engine="netcdf4", chunks={}, parallel=False)
                ds = ds.sortby("time").sortby("lat").sortby("lon")
                if "precipitation" not in ds or ds.precipitation.attrs.get("units") != "mm/day":
                    raise ValueError("Expected daily precipitation in mm/day.")
                times = pd.DatetimeIndex(ds.time.values)
                if times.empty or times.has_duplicates or not times.equals(times.normalize()):
                    raise ValueError("Expected unique daily timestamps.")
                if any(ds.sizes.get(axis, 0) < 2 for axis in ("lat", "lon")):
                    raise ValueError("Expected a latitude/longitude grid.")
                if "is_late" in ds and (ds.is_late.dims != ("time",) or not np.isin(ds.is_late.values, [0, 1]).all()):
                    raise ValueError("Expected is_late(time) with only 0/1 flags.")
                if file_signature(files) != signature:
                    raise ValueError("Data files changed while opening; retry after the update completes.")
                self._dataset, self._signature = ds, signature
                self.generation += 1
                return ds
            except (OSError, ValueError, KeyError) as error:
                if ds is not None:
                    ds.close()
                raise DatasetUnavailable("Cannot open local precipitation data. Check DATA_DIR and file format.") from error

    def valid_cells(self) -> np.ndarray:
        """Cells with observations (land/coast mask), cached per grid generation."""
        with self.lock:
            ds = self.open()
            if self._valid is None or self._valid[0] != self.generation:
                mask = ds.precipitation.isel(time=slice(0, 31)).notnull().any("time").values
                self._valid = (self.generation, mask)
            return self._valid[1]

    def close(self):
        with self.lock:
            if self._dataset is not None:
                self._dataset.close()
                self._dataset = None
            self._signature = None
            self._valid = None


def grid_bounds(ds: xr.Dataset) -> dict[str, float]:
    dx = float(np.median(np.diff(ds.lon.values)))
    dy = float(np.median(np.diff(ds.lat.values)))
    return {
        "west": round(float(ds.lon.min()) - dx / 2, 5),
        "east": round(float(ds.lon.max()) + dx / 2, 5),
        "south": round(float(ds.lat.min()) - dy / 2, 5),
        "north": round(float(ds.lat.max()) + dy / 2, 5),
    }


def describe(ds: xr.Dataset) -> dict:
    times = pd.DatetimeIndex(ds.time.values)
    breaks = np.flatnonzero(np.diff(times.values).astype("timedelta64[D]").astype(int) > 1) + 1
    segments = np.split(np.arange(len(times)), breaks)
    flags = late_flags(ds)
    available = pd.Series(1.0, index=times).mask(flags).reindex(pd.date_range(times[0], times[-1]))
    return {
        "id": "precipitation", "name": "Daily precipitation",
        "definition": "Daily precipitation depth, including rain and melted snow. One millimeter equals one liter per square meter.",
        "source": ds.attrs.get("source", "GPM IMERG Final V07"), "units": "mm/day",
        "start_date": times[0].date().isoformat(), "end_date": times[-1].date().isoformat(),
        "available_days": len(times),
        "available_periods": [{"start_date": times[s[0]].date().isoformat(), "end_date": times[s[-1]].date().isoformat()} for s in segments],
        "bbox": grid_bounds(ds), "resolution_deg": round(float(np.median(np.diff(ds.lat.values))), 5),
        "seasonality_available": supports_seasonality(aggregate(available, "monthly")),
        "late_from": str(flags.index[flags][0].date()) if flags.any() else None,
        "preliminary_days": int(flags.sum()),
        "final_end": final_end(ds).date().isoformat() if final_end(ds) is not None else None,
    }
