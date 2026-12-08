import json
from collections import OrderedDict
from dataclasses import asdict
from threading import Lock

import numpy as np
import pandas as pd

from shapely.geometry import shape

from app.datasets.imerg import LATE_BIAS, DatasetUnavailable, final_end, late_flags
from app.measures.catalog import CATALOG, SEASONS
from app.measures.insights import COMBINED, aligned_to_a, shared_window, verdict
from app.measures.methods import DAILY, MONTHLY
from app.measures.temperature import TEMPERATURE, Sources
from app.polygons import normalized_polygon, polygon_area_km2
from app.providers.local_monthly import monthly_place_series
from app.timeseries.cells import KM_PER_DEG
from app.timeseries.extract import extract, extract_region
from app.timeseries.polygon import extract_polygon, polygon_weights

CELL_DEG = 0.1
MERRA2_CELL_DEG = (0.5, 0.625)  # lat, lon
PRODUCTS = {"precipitation_monthly": "GPM_3IMERGM_07 (local monthly)",
            "precipitation_daily": "GPM_3IMERGDF_07 (Final days only; IMERG Late excluded)",
            "temperature_monthly": "MERRA-2 M2TMNXSLV v5.12.4 (T2M)",
            "temperature_daily": "MERRA-2 M2SDNXSLV v5.12.4 (T2MMAX/T2MMIN/T2MMEAN)"}
SOURCE_NAMES = {"precipitation_monthly": "monthly IMERG Final", "precipitation_daily": "daily IMERG Final",
                "temperature_monthly": "monthly MERRA-2 temperature", "temperature_daily": "daily MERRA-2 temperature"}


def place_label(spatial: dict) -> str:
    location = spatial["location"]
    if location["type"] == "region":
        return f"{location['name']} ({location['code']})"
    if location["type"] == "point":
        return f"Cell ({location['latitude']:.2f}, {location['longitude']:.2f})"
    if location["type"] == "bbox":
        return "Rectangle"
    return location.get("name") or "Polygon"


def clean(value):
    """NaN/inf -> null, numpy scalars -> Python, keys -> strings (strict JSON)."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, pd.Timestamp):
        return str(value.date())
    return value


class MeasureService:
    def __init__(self, grid, zonal, monthly, maximum, temp_monthly=None, temp_daily=None, geometries=None):
        self.grid, self.zonal, self.monthly, self.maximum = grid, zonal, monthly, maximum
        self.temp_monthly, self.temp_daily, self.geometries = temp_monthly, temp_daily, geometries
        self._daily_cache: OrderedDict = OrderedDict()
        self._cache_lock = Lock()

    # -- data access -------------------------------------------------------
    def daily(self, location: dict) -> tuple[pd.Series, str]:
        """Full daily Final series (mm/day) for a place; IMERG Late days are excluded (NaN)."""
        with self.grid.lock:
            ds = self.grid.open()
            key = (self.grid.generation, json.dumps(location, sort_keys=True))
            with self._cache_lock:
                if key in self._daily_cache:
                    self._daily_cache.move_to_end(key)
                    return self._daily_cache[key]
            times = pd.DatetimeIndex(ds.time.values)
            first, last = times[0].date(), times[-1].date()
            if location["type"] == "region":
                daily, spatial, _ = extract_region(self.zonal.open(), location["code"], first, last)
            elif location["type"] == "polygon":
                daily, spatial, _ = extract_polygon(ds, location, first, last, self.maximum)
            else:
                daily, spatial, _ = extract(ds, location, first, last, self.grid.valid_cells())
            flags = late_flags(ds).reindex(daily.index, fill_value=False)
        result = (daily.mask(flags), place_label(spatial))
        with self._cache_lock:
            self._daily_cache[key] = result
            while len(self._daily_cache) > 32:
                self._daily_cache.popitem(last=False)
        return result

    def monthly_series(self, location: dict, variable: str = "precipitation") -> tuple[pd.Series, str]:
        series, spatial, _ = monthly_place_series(self.monthly, location, self.maximum, variable)
        return series, place_label(spatial)

    def _store(self, store, name):
        if store is None:
            raise DatasetUnavailable(f"Local {name} files are not configured.")
        return store

    def temperature_monthly(self, location: dict, variable: str | None = None) -> tuple[pd.Series, str]:
        store = self._store(self.temp_monthly, "monthly temperature")
        series, spatial, _ = monthly_place_series(store, location, self.maximum, variable)
        return series, place_label(spatial)

    def temperature_daily(self, location: dict, variable: str = "t2m_max") -> tuple[pd.Series, str]:
        store = self._store(self.temp_daily, "daily temperature")
        series, spatial, _ = monthly_place_series(store, location, self.maximum, variable)
        # Pad to whole calendar years so a season cut by the start/end of the record counts as incomplete.
        full = pd.date_range(f"{series.index[0].year}-01-01", f"{series.index[-1].year}-12-31", freq="D")
        return series.reindex(full), place_label(spatial)

    def map_fields(self, location: dict) -> dict:
        """Monthly temperature and precipitation on the MERRA-2 cells covering a place. Each MERRA-2 cell
        gets the cos(lat)-weighted mean of the IMERG 0.1° cells whose centers fall inside it."""
        from app.timeseries.polygon import polygon_weights
        geometry, _ = self.geometries.resolve(location)
        polygon = shape(geometry)
        with self.monthly.lock:
            tgrid, _ = self._store(self.temp_monthly, "monthly temperature").open()
            pgrid, _ = self.monthly.open()
            lat, lon = tgrid.lat.values.astype(float), tgrid.lon.values.astype(float)
            ii, jj, frac = polygon_weights(polygon, lat, lon)
            times = pd.DatetimeIndex(tgrid.time.values).intersection(pd.DatetimeIndex(pgrid.time.values))
            temp = tgrid.t2m.sel(time=times).values[:, ii, jj]
            dy, dx = MERRA2_CELL_DEG
            plat, plon = pgrid.lat.values.astype(float), pgrid.lon.values.astype(float)
            window = pgrid.precipitation.sel(
                time=times, lat=slice(lat[ii].min() - dy, lat[ii].max() + dy),
                lon=slice(lon[jj].min() - dx, lon[jj].max() + dx)).values
            wl = plat[(plat >= lat[ii].min() - dy) & (plat <= lat[ii].max() + dy)]
            wn = plon[(plon >= lon[jj].min() - dx) & (plon <= lon[jj].max() + dx)]
        # Conservative remap: each IMERG cell counts by the area it shares with the MERRA-2 cell, so border
        # and coastal slivers still get rain from the IMERG cells that straddle them.
        half = CELL_DEG / 2
        precip = np.full(temp.shape, np.nan)
        for c, (i, j) in enumerate(zip(ii, jj)):
            oy = np.clip(np.minimum(wl + half, lat[i] + dy / 2) - np.maximum(wl - half, lat[i] - dy / 2), 0, None)
            ox = np.clip(np.minimum(wn + half, lon[j] + dx / 2) - np.maximum(wn - half, lon[j] - dx / 2), 0, None)
            rows, cols = oy > 0, ox > 0
            block = window[:, rows][:, :, cols]
            w = (oy[rows] * np.cos(np.deg2rad(wl[rows])))[:, None] * ox[cols][None, :]
            ok = np.isfinite(block)
            with np.errstate(invalid="ignore", divide="ignore"):
                precip[:, c] = (np.where(ok, block, 0) * w).sum((1, 2)) / (ok * w).sum((1, 2))
        keep = np.isfinite(temp).all(0) & np.isfinite(precip).all(0)
        cells = [(float(lat[i]), float(lon[j]), float(f)) for i, j, f, k in zip(ii, jj, frac, keep) if k]
        label = place_label({"location": {**location, **({"name": self.geometries.regions[location["code"]]["name"]}
                                                           if location["type"] == "region" else {})}})
        return {"time": times, "temperature": temp[:, keep], "precipitation": precip[:, keep],
                "cells": cells, "label": label}

    def sources(self) -> Sources:
        return Sources(self.temperature_monthly, self.temperature_daily, self.monthly_series, self.daily,
                       self.map_fields if self.geometries is not None else None)

    # -- catalog -----------------------------------------------------------
    def sources_available(self) -> tuple[dict, dict]:
        """Years (and last date) available for statistics per local dataset; IMERG Final only."""
        years, last = {}, {}
        with self.grid.lock:
            try:
                ds = self.grid.open()
                end = final_end(ds)
                times = pd.DatetimeIndex(ds.time.values)
                years["precipitation_daily"] = [int(times[0].year), int(end.year)] if end is not None else None
                last["precipitation_daily"] = end.date().isoformat() if end is not None else None
            except DatasetUnavailable:
                years["precipitation_daily"] = last["precipitation_daily"] = None
            for name, store in (("precipitation_monthly", self.monthly), ("temperature_monthly", self.temp_monthly),
                                ("temperature_daily", self.temp_daily)):
                try:
                    if store is None or not store.available():
                        raise DatasetUnavailable(name)
                    grid, _ = store.open()
                    times = pd.DatetimeIndex(grid.time.values)
                    years[name] = [int(times[0].year), int(times[-1].year)]
                    last[name] = times[-1].strftime("%Y-%m-%d" if store.spec.daily else "%Y-%m")
                except DatasetUnavailable:
                    years[name] = last[name] = None
        return years, last

    @staticmethod
    def measure_years(measure, years: dict, last: dict):
        """Years shared by every dataset a measure reads (None if one is missing) and the binding end date."""
        spans = [years.get(source) for source in measure.sources]
        if not all(spans):
            return None, None
        first, final = max(s[0] for s in spans), min(s[1] for s in spans)
        binding = min(measure.sources, key=lambda source: (years[source][1], last[source]))
        return ([first, final] if first <= final else None), (binding, last[binding])

    def years_available(self) -> tuple[dict, dict]:
        """Backward-compatible view by precipitation scale."""
        years, last = self.sources_available()
        return ({"daily": years["precipitation_daily"], "monthly": years["precipitation_monthly"]},
                {"daily": last["precipitation_daily"], "monthly": last["precipitation_monthly"]})

    def check_years(self, measure, request) -> None:
        """Reject years outside the available Final data with a clear message instead of an empty result."""
        span, binding = self.measure_years(measure, *self.sources_available())
        if not span:
            return
        first, final = span
        source, last_date = binding
        names = {"period": "Period", "baseline": "Reference period", "a": "Period A", "b": "Period B"}
        for field, name in names.items():
            value = getattr(request, field)
            if value is None or (field == "baseline" and "baseline" not in request.model_fields_set):
                continue
            if value[1] > final:
                late = (" Later dates only have preliminary IMERG Late data, which is shown on the maps but not used "
                        f"in statistics. {LATE_BIAS}") if source == "precipitation_daily" else ""
                raise ValueError(f"{name} {value[0]}–{value[1]}: {SOURCE_NAMES[source]} data end on "
                                 f"{last_date}.{late} Use years up to {final}.")
            if value[0] < first:
                raise ValueError(f"{name} {value[0]}–{value[1]}: {measure.scale} data start in {first}.")

    def catalog(self) -> list[dict]:
        years, last = self.sources_available()
        rows = []
        for m in CATALOG.values():
            span, _ = self.measure_years(m, years, last)
            missing = [SOURCE_NAMES[s] for s in m.sources if not years.get(s)]
            rows.append({**asdict(m), "sources": list(m.sources), "available": span is not None,
                         "available_years": span,
                         "reason": "" if span else f"Local data files are missing: {', '.join(missing)}."})
        return rows

    # -- computation -------------------------------------------------------
    def resolution_note(self, location: dict, measure=None) -> dict | None:
        """Warn when a drawn area is of the order of one grid cell (IMERG 0.1° ≈ 11 km; MERRA-2 ≈ 55 km)."""
        if location["type"] == "polygon":
            polygon = normalized_polygon(location["geometry"])
        elif location["type"] == "bbox":
            polygon = normalized_polygon({"type": "Polygon", "coordinates": [[
                [location["west"], location["south"]], [location["east"], location["south"]],
                [location["east"], location["north"]], [location["west"], location["north"]],
                [location["west"], location["south"]]]]})
        else:
            return None
        area = polygon_area_km2(polygon)
        latitude = polygon.centroid.y
        if measure is not None and measure.variable != "precipitation" and self.temp_monthly is not None:
            dy, dx = MERRA2_CELL_DEG  # temperature (and combined) results live on the coarser MERRA-2 grid
            store = self.temp_monthly
            with store.lock:
                grid, _ = store.open()
                lat, lon = grid.lat.values, grid.lon.values
        else:
            dy = dx = CELL_DEG
            with self.grid.lock:
                ds = self.grid.open()
                lat, lon = ds.lat.values, ds.lon.values
        cell = dy * dx * KM_PER_DEG ** 2 * np.cos(np.deg2rad(latitude))
        ii, _, _ = polygon_weights(polygon, lat, lon)
        note = {"area_km2": round(area, 1), "cells_touched": int(len(ii)), "equivalent_cells": round(area / cell, 2)}
        if area < 3 * cell:
            size = "less than one cell" if area < cell else f"about {area / cell:.1f} cells"
            note["warning"] = (f"The area ({area:,.0f} km²) equals {size} of ~{cell:,.0f} km² (touches {len(ii)}). "
                               "The result describes those whole cells, not variation inside the shape.")
        return note

    def compute(self, request, sources: Sources | None = None) -> dict:
        measure = CATALOG[request.measure]
        place = request.place.model_dump()
        params = {"months": request.months, "period": request.period, "baseline": request.baseline,
                  "threshold": request.threshold, "days": request.days, "scale": request.scale,
                  "a": request.a, "b": request.b,
                  "place2": request.place2.model_dump() if request.place2 else None}
        self.check_years(measure, request)
        if request.season:
            if measure.scale == "daily":
                params["season"] = request.season
            else:
                params["months"] = SEASONS[request.season]["months"]
        if measure.variable != "precipitation":
            params.update(percentile=request.percentile, temp_threshold=request.temp_threshold,
                          min_run=request.min_run, baseline_explicit="baseline" in request.model_fields_set)
            result = TEMPERATURE[measure.id](sources or self.sources(), place, **params)
            result["product"] = " + ".join(PRODUCTS[s] for s in measure.sources)
            result["variable"] = measure.variable
            span, (_, last_date) = self.measure_years(measure, *self.sources_available())
            result["data_until"] = last_date
        elif measure.scale == "daily":
            result = DAILY[measure.id](self.daily, place, **params)
            result["product"] = "GPM_3IMERGDF_07 (Final days only; IMERG Late excluded)"
            _, last = self.years_available()
            result["data_until"] = f"{last['daily']} (IMERG Final; preliminary days are excluded)"
        else:
            result = MONTHLY[measure.id](self.monthly_series, place, **params)
            result["product"] = "GPM_3IMERGM_07 (local monthly)"
        if request.season and measure.scale == "monthly" and "months" in result:
            result["months"] = SEASONS[request.season]["monthly"]
        note = self.resolution_note(place, measure)
        if note:
            result["resolution"] = note
        return clean(result)

    # -- A | B insights ------------------------------------------------------
    def bound_sources(self, temperature_place: dict, precipitation_place: dict) -> Sources:
        """Sources where temperature always comes from one place and rain from another."""
        same = temperature_place == precipitation_place
        return Sources(lambda _p, variable=None: self.temperature_monthly(temperature_place, variable),
                       lambda _p, variable="t2m_max": self.temperature_daily(temperature_place, variable),
                       lambda _p, variable="precipitation": self.monthly_series(precipitation_place, variable),
                       lambda _p: self.daily(precipitation_place),
                       self.map_fields if same and self.geometries is not None else None)

    def insights(self, request) -> dict:
        from app.schemas.measures import MeasureRequest
        a, b = request.a.model_dump(), request.b.model_dump()
        if a["variable"] == b["variable"]:
            return {"applicable": False, "insights": [],
                    "note": f"Both panels show {a['variable']}: run the same measure in A and B to compare them."}
        adjustments = []
        if request.align == "a":  # guardrail: one place and one time window for both variables
            a, b, adjustments = aligned_to_a(a, b)
            for item in adjustments:
                if item["field"] == "place":
                    item["from"], item["to"] = (self.monthly_series(item["from"])[1], self.monthly_series(item["to"])[1])
        temp, rain = (a, b) if a["variable"] == "temperature" else (b, a)
        window = shared_window(a, b)
        ctx = {"temperature_place": temp["place"], "precipitation_place": rain["place"],
               "same_place": temp["place"] == rain["place"]}
        sources = self.bound_sources(temp["place"], rain["place"])
        labels = None
        rows = []
        available, last = self.sources_available()
        for measure_id in COMBINED:
            measure = CATALOG[measure_id]
            result = error = None
            span, _ = self.measure_years(measure, available, last)
            period = window["period"]
            if span is None:
                error = "Local data files for this measure are missing."
            elif period and (period[1] < span[0] or period[0] > span[1]):
                error = f"No shared years with this measure's data ({span[0]}–{span[1]})."
            else:
                clipped = (max(period[0], span[0]), min(period[1], span[1])) if period else None
                try:
                    body = MeasureRequest(measure=measure_id, place=temp["place"], months=window["months"],
                                          season=window["season"], period=clipped, days=request.days,
                                          scale=request.scale, percentile=request.percentile)
                    result = self.compute(body, sources)
                    if not ctx["same_place"]:
                        labels = labels or (self.temperature_monthly(temp["place"])[1],
                                            self.monthly_series(rain["place"])[1])
                        result["place"] = f"Temperature: {labels[0]} · Rain: {labels[1]}"
                except (ValueError, DatasetUnavailable) as failure:
                    error = str(failure)
            rows.append({"measure_id": measure_id, "name": measure.name, "question": measure.question,
                         "scale": measure.scale, **verdict(measure_id, result, ctx, error), "result": result})
        rows.sort(key=lambda row: (not row["shown"], not row["relevant"]))
        return clean({"applicable": True, "temperature_panel": "A" if temp is a else "B",
                      "align": request.align, "adjustments": adjustments,
                      "months": window["months"], "season": window["season"], "period": window["period"],
                      "same_place": ctx["same_place"], "insights": rows})

    def climograph(self, place: dict, start, end) -> dict:
        from app.services.temperature import climograph
        rain, label = self.monthly_series(place)
        heat, _ = self.temperature_monthly(place)
        return clean({"place": label, **climograph(rain, heat, start, end)})
