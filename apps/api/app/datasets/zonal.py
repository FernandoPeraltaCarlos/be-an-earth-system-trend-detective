from pathlib import Path
from unicodedata import combining, normalize

import numpy as np
import pandas as pd
import xarray as xr

from app.datasets.imerg import DatasetUnavailable, ImergDataset, file_signature
from app.datasets.provenance import validate_manifest


class ZonalDataset:
    """Optional regional series, synchronized with the local IMERG grid."""

    def __init__(self, directory: Path, grid: ImergDataset, manifest: Path | None = None):
        self.directory = directory
        self.grid = grid
        self.lock = grid.lock  # Both readers use NetCDF; keep a single lock order.
        self._dataset: xr.Dataset | None = None
        self._signature = None
        self._grid_generation = None
        self.manifest = manifest or directory / "zonal_provenance.json"

    def open(self) -> xr.Dataset:
        with self.lock:
            grid = self.grid.open()
            path = self.directory / "zonal_series.nc"
            if not path.exists():
                self.close()
                raise DatasetUnavailable("Regional data file zonal_series.nc is missing. Point and rectangle queries remain available.")
            if not self.manifest.is_file():
                self.close()
                raise DatasetUnavailable("Regional provenance manifest is missing. Point and polygon queries remain available.")
            signature = file_signature([path, self.manifest])
            if self._dataset is not None and signature == self._signature and self._grid_generation == self.grid.generation:
                return self._dataset
            if self._signature == signature and self._grid_generation is not None and self._grid_generation != self.grid.generation:
                raise DatasetUnavailable("Grid changed but regional data were not refreshed. Update both files together.")
            self.close()
            ds = None
            try:
                ds = xr.open_dataset(path, engine="netcdf4", chunks={})
                if set(ds.precipitation.dims) != {"region", "time"} or ds.precipitation.attrs.get("units") != "mm/day":
                    raise ValueError("Expected regional daily precipitation in mm/day.")
                for coord in ("nombre", "nivel", "cve_ent", "area_km2"):
                    if ds[coord].dims != ("region",):
                        raise ValueError(f"Invalid regional coordinate: {coord}.")
                    ds[coord].load()  # Small catalog metadata; precipitation remains lazy.
                codes = ds.region.values.astype(str)
                if len(codes) != len(set(codes)) or "00" not in codes:
                    raise ValueError("Expected unique region codes and country 00.")
                levels = set(ds.nivel.values.astype(str))
                if not levels <= {"pais", "estado", "municipio"}:
                    raise ValueError("Unknown regional level.")
                areas = ds.area_km2.values
                if not (np.isfinite(areas) & (areas > 0)).all():
                    raise ValueError("Regional areas must be positive and finite.")
                if not ds.attrs.get("method") or not ds.attrs.get("boundaries"):
                    raise ValueError("Regional method and boundary source are required.")
                if not pd.DatetimeIndex(ds.time.values).equals(pd.DatetimeIndex(grid.time.values)):
                    raise ValueError("Regional and grid time axes differ. Copy the updated grid and zonal files together.")
                validate_manifest(self.directory, self.manifest)
                if file_signature(sorted(self.directory.glob("imerg_mexico_daily_*.nc"))) != self.grid.signature:
                    raise ValueError("Grid files changed while validating regional provenance; retry.")
                if file_signature([path, self.manifest]) != signature:
                    raise ValueError("Regional file changed while opening. Retry after the update completes.")
                self._dataset = ds
                self._signature, self._grid_generation = signature, self.grid.generation
                return ds
            except DatasetUnavailable:
                if ds is not None:
                    ds.close()
                raise
            except (OSError, ValueError, KeyError, AttributeError) as error:
                if ds is not None:
                    ds.close()
                raise DatasetUnavailable(f"Cannot use regional data: {error}") from error

    def close(self):
        with self.lock:
            if self._dataset is not None:
                self._dataset.close()
                self._dataset = None
            self._signature = None
            self._grid_generation = None


def region_details(ds: xr.Dataset, code: str) -> dict:
    if code not in ds.region.values:
        raise ValueError("Unknown region code.")
    index = ds.get_index("region").get_loc(code)
    return {
        "code": code,
        "name": str(ds.nombre.values[index]),
        "level": str(ds.nivel.values[index]),
        "area_km2": float(ds.area_km2.values[index]),
    }


def catalog(ds: xr.Dataset) -> dict:
    regions = [region_details(ds, str(code)) for code in ds.region.values]
    parents = dict(zip(ds.region.values.astype(str), ds.cve_ent.values.astype(str)))

    def name_key(region):
        return "".join(char for char in normalize("NFKD", region["name"]) if not combining(char)).casefold()

    states = []
    for state in sorted((r for r in regions if r["level"] == "estado"), key=name_key):
        municipalities = [
            region for region in regions
            if region["level"] == "municipio" and parents[region["code"]] == state["code"]
        ]
        states.append({**state, "municipalities": sorted(municipalities, key=name_key)})
    return {
        "country": next(region for region in regions if region["code"] == "00"),
        "states": states,
        "source": ds.attrs["boundaries"],
        "method": ds.attrs["method"],
    }
