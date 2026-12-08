import json
import logging
from time import monotonic

import pandas as pd

from app.providers.earth_engine import EarthEngineProvider
from app.providers.local import LocalProvider
from app.providers.local_monthly import LocalMonthlyProvider
from app.services.cache import QueryCache
from app.services.precipitation import aggregate_totals, short_period_frame
from app.timeseries.aggregate import monthly_anomalies, supports_seasonality
from app.trends.stats import analyze


logger = logging.getLogger("uvicorn.error")


class PrecipitationService:
    def __init__(self, settings, grid, zonal, geometries, monthly):
        self.providers = {
            "earth_engine": EarthEngineProvider(settings, geometries),
            "local": LocalProvider(grid, zonal, settings.ee_max_region_km2),
            "local_monthly": LocalMonthlyProvider(monthly, settings.ee_max_region_km2),
        }
        self.cache = QueryCache(settings.cache_max_entries, settings.cache_ttl_seconds,
                                settings.ee_max_concurrent, settings.ee_timeout_seconds + 5)

    def run(self, parameters):
        began = monotonic()
        provider = self.providers[parameters.provider]
        load = lambda: provider.query(parameters.location.model_dump(), parameters.start_date, parameters.end_date)
        if parameters.provider == "earth_engine":
            key = json.dumps({"provider": parameters.provider, "location": parameters.location.model_dump(),
                              "start": str(parameters.start_date), "end": str(parameters.end_date)}, sort_keys=True)
            monthly, cached = self.cache.get(key, load)
        else:
            monthly, cached = load(), False
        if parameters.frequency in ("daily", "weekly"):
            if monthly.daily is None:
                raise ValueError("Daily and weekly views require the local daily product.")
            frame = short_period_frame(monthly.daily, monthly.late, parameters.frequency)
        else:
            frame = aggregate_totals(monthly.frame, parameters.frequency)
        raw = frame.value
        final_monthly = monthly.frame.assign(value=monthly.frame.get("analysis_value", monthly.frame.value))
        eligible = supports_seasonality(final_monthly)
        if parameters.remove_seasonality and not eligible:
            raise ValueError("Seasonality removal requires at least two complete observations for every calendar month (two observed annual cycles).")
        final_raw = frame.analysis_value
        analysis_values = monthly_anomalies(final_raw) if parameters.remove_seasonality else final_raw
        values = raw - final_raw.groupby(final_raw.index.month).transform("mean") if parameters.remove_seasonality else raw
        statistics, fitted = analyze(analysis_values, final_raw if parameters.remove_seasonality else None)
        warnings = list(monthly.warnings)
        if statistics is None:
            warnings.append("Fewer than three complete observations: trend and significance were not calculated.")
        if frame.value.isna().any():
            warnings.append("Incomplete months/years and missing observations are excluded; no scaling, interpolation or zero filling is applied.")
        if not eligible:
            warnings.append("Insufficient observed annual cycles for climatic interpretation.")
        if not parameters.remove_seasonality:
            warnings.append("Seasonality has not been removed and may influence the trend.")
        else:
            warnings.append("Anomalies use calendar-month means from this selected sample, not an external climate normal.")
        if parameters.frequency in ("daily", "weekly"):
            warnings.append("Daily and weekly totals are dominated by dry days and the seasonal cycle; their linear trend is descriptive only. Use monthly or annual views, or the measures panel, for inference.")
        warnings.append("Exploratory statistics: serial correlation is not corrected by OLS or standard Mann-Kendall; significance does not establish causality.")
        missing = int((frame.expected_days - frame.valid_days).sum())
        if missing:
            warnings.append(f"{missing} calendar days are not represented. Missing precipitation is never treated as zero.")
        if frame.late_days.sum():
            warnings.append("Preliminary IMERG Late is shown for context. Every period containing Late is excluded from trend, significance and the seasonal baseline.")
        area = monthly.spatial.get("area_km2", monthly.spatial["location"].get("area_km2"))
        complete = raw.dropna()
        descriptive = {
            "total_mm": float(complete.sum()) if len(complete) else None,
            "mean_mm": float(complete.mean()) if len(complete) else None,
            "max_mm": float(complete.max()) if len(complete) else None,
            "max_date": complete.idxmax().date() if len(complete) else None,
            "complete_periods": len(complete),
            "includes_preliminary": bool(((frame.late_days > 0) & raw.notna()).any()),
            "area_km2": area,
        }

        def nullable(value):
            return None if pd.isna(value) else float(value)

        result = {
            "series": [
                {"date": stamp.date(), "value": nullable(values.loc[stamp]),
                 "raw_value": nullable(raw.loc[stamp]), "trend_value": nullable(fitted.loc[stamp]),
                 "valid_days": int(row.valid_days), "expected_days": int(row.expected_days),
                 "analysis_value": nullable(analysis_values.loc[stamp]),
                 "final_days": int(row.final_days), "late_days": int(row.late_days),
                 "quality": "missing" if pd.isna(row.value) else "mixed" if row.late_days and row.final_days else "preliminary" if row.late_days else "final"}
                for stamp, row in frame.iterrows()
            ],
            "trend": statistics, "significant": statistics["ols"]["significant"] if statistics else None,
            "meta": {
                "provider": monthly.provider, "product": monthly.product, "source": monthly.source,
                "units": "mm", "original_units": monthly.original_units, "cached": cached,
                "frequency": parameters.frequency, "remove_seasonality": parameters.remove_seasonality,
                "start_date": monthly.start, "end_date": monthly.end, "n": int(analysis_values.notna().sum()),
                "displayed_periods": int(values.notna().sum()),
                "late_from": monthly.late_from, "preliminary_days": int(frame.late_days.sum()),
                "observed_days": int(frame.valid_days.sum()), "missing_days": missing,
                "coverage": float(frame.valid_days.sum() / frame.expected_days.sum()),
                "coverage_basis": "calendar days represented; EE observations are monthly, not daily samples",
                **monthly.spatial,
            }, "warnings": warnings, "descriptive": descriptive,
        }
        logger.info("Precipitation provider=%s cached=%s elapsed_ms=%.1f", monthly.provider, cached, (monotonic() - began) * 1000)
        return result
