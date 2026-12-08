"""Temperature time series (MERRA-2), shaped exactly like the precipitation trend response.

Temperature is averaged, never summed: weeks, months and years are means of complete periods.
Trend statistics are the same as for rainfall (OLS, Mann-Kendall, seasonal Mann-Kendall), in °C.
"""
from datetime import date

import numpy as np
import pandas as pd

from app.datasets.imerg import grid_bounds
from app.datasets.monthly import MonthlyDataset
from app.providers.local_monthly import monthly_place_series
from app.timeseries.aggregate import monthly_anomalies, supports_seasonality
from app.trends.stats import analyze

PROVIDERS = {
    "local_temperature": ("MERRA-2 M2TMNXSLV v5.12.4 (monthly mean T2M)", "monthly"),
    "local_temperature_daily": ("MERRA-2 M2SDNXSLV v5.12.4 (daily mean T2M)", "daily"),
}


def _frame(values: pd.Series, valid: pd.Series, expected) -> pd.DataFrame:
    return pd.DataFrame({"value": values, "analysis_value": values, "valid_days": valid.astype(int),
                         "expected_days": expected, "final_days": valid.astype(int), "late_days": 0}, index=values.index)


def daily_frame(daily: pd.Series, frequency: str) -> pd.DataFrame:
    """Daily values, or means of complete weeks (Monday–Sunday), months or years."""
    if frequency == "daily":
        return _frame(daily, daily.notna(), 1)
    if frequency == "weekly":
        rule = dict(rule="W-MON", closed="left", label="left")
        counts = daily.resample(**rule).count()
        return _frame(daily.resample(**rule).mean().where(counts == 7), counts, 7)
    rule = "MS" if frequency == "monthly" else "YS"
    counts = daily.resample(rule).count()
    periods = counts.index.to_period("M" if frequency == "monthly" else "Y")
    expected = (periods.end_time.normalize() - periods.start_time).days + 1
    return _frame(daily.resample(rule).mean().where(counts == expected), counts, expected)


def monthly_frame(monthly: pd.Series, frequency: str) -> pd.DataFrame:
    days = monthly.index.days_in_month
    frame = _frame(monthly, pd.Series(np.where(monthly.notna(), days, 0), index=monthly.index), days)
    if frequency == "monthly":
        return frame
    counts = monthly.resample("YS").count()
    annual = monthly.resample("YS").mean().where(counts == 12)
    return _frame(annual, frame.valid_days.resample("YS").sum(),
                  np.where(annual.index.is_leap_year, 366, 365))


class TemperatureSeriesService:
    def __init__(self, monthly: MonthlyDataset, daily: MonthlyDataset, maximum: float):
        self.stores = {"local_temperature": monthly, "local_temperature_daily": daily}
        self.maximum = maximum

    def info(self, provider: str) -> dict:
        store = self.stores[provider]
        product, scale = PROVIDERS[provider]
        with store.lock:
            grid, _ = store.open()
            times = pd.DatetimeIndex(grid.time.values)
            bbox = grid_bounds(grid)
        end = times[-1] + pd.offsets.MonthEnd(0) if scale == "monthly" else times[-1]
        days = int(np.sum(times.days_in_month)) if scale == "monthly" else len(times)
        return {
            "id": "temperature", "name": f"{scale.capitalize()} 2-m air temperature",
            "definition": "Air temperature 2 m above the ground from the NASA MERRA-2 reanalysis, in °C.",
            "source": product, "units": "°C", "original_units": "K",
            "start_date": times[0].date().isoformat(), "end_date": end.date().isoformat(),
            "available_days": days,
            "available_periods": [{"start_date": times[0].date().isoformat(), "end_date": end.date().isoformat()}],
            "bbox": bbox, "resolution_deg": 0.5, "seasonality_available": len(times) >= (24 if scale == "monthly" else 730),
            "late_from": None, "preliminary_days": 0, "final_end": end.date().isoformat(),
            "provider": provider, "configured": True, "product": product, "coverage_verified": True,
            "notes": "MERRA-2 grid of 0.5° × 0.625° (~55 km): small areas share one cell.",
        }

    def run(self, parameters) -> dict:
        provider = parameters.provider
        store = self.stores[provider]
        product, scale = PROVIDERS[provider]
        location = parameters.location.model_dump()
        variable = "t2m_mean" if scale == "daily" else None
        series, spatial, warnings = monthly_place_series(store, location, self.maximum, variable)
        start, end = pd.Timestamp(parameters.start_date), pd.Timestamp(parameters.end_date)
        if scale == "daily":
            window = series[(series.index >= start) & (series.index <= end)]
            if window.dropna().empty:
                raise ValueError(f"No daily temperature between {start.date()} and {end.date()} "
                                 f"(available {series.index[0].date()} to {series.index[-1].date()}).")
            full = pd.date_range(start, end, freq="D")
            frame = daily_frame(window.reindex(full), parameters.frequency)
            monthly_for_seasonality = daily_frame(window.reindex(full), "monthly")
        else:
            months = series.index
            inside = (months >= start) & ((months + pd.offsets.MonthEnd(0)) <= end)
            window = series[inside]
            if window.dropna().empty:
                raise ValueError(f"No complete months of temperature between {start.date()} and {end.date()} "
                                 f"(available {months[0].date()} to {(months[-1] + pd.offsets.MonthEnd(0)).date()}).")
            frame = monthly_frame(window, parameters.frequency)
            monthly_for_seasonality = monthly_frame(window, "monthly")
            if (start.day != 1) or (end != end + pd.offsets.MonthEnd(0)):
                warnings.append("Months only partly inside the requested dates are excluded.")
        eligible = supports_seasonality(monthly_for_seasonality)
        if parameters.remove_seasonality and not eligible:
            raise ValueError("Seasonality removal requires at least two complete observations for every calendar month.")
        raw = frame.value
        analysis = monthly_anomalies(raw) if parameters.remove_seasonality else raw
        statistics, fitted = analyze(analysis, raw if parameters.remove_seasonality else None)
        if statistics is None:
            warnings.append("Fewer than three complete observations: trend and significance were not calculated.")
        if frame.value.isna().any():
            warnings.append("Incomplete periods are left empty; temperature is never interpolated.")
        if not parameters.remove_seasonality and parameters.frequency in ("daily", "weekly", "monthly"):
            warnings.append("Seasonality has not been removed and dominates the trend at this frequency.")
        warnings += ["MERRA-2 is a reanalysis on a 0.5° × 0.625° grid (~55 km); production streams change in 2001 "
                     "and 2011.",
                     "Exploratory statistics: serial correlation is not corrected by OLS or standard Mann-Kendall; "
                     "the Measures panel uses autocorrelation-corrected tests."]
        complete = raw.dropna()
        expected = frame.expected_days
        observed = int(frame.valid_days.sum())
        total = int(np.sum(expected))
        area = spatial.get("area_km2", spatial["location"].get("area_km2"))

        def nullable(value):
            return None if pd.isna(value) else float(value)

        return {
            "series": [{"date": stamp.date(), "value": nullable(analysis.loc[stamp] if parameters.remove_seasonality else raw.loc[stamp]),
                        "raw_value": nullable(raw.loc[stamp]), "trend_value": nullable(fitted.loc[stamp]),
                        "valid_days": int(row.valid_days), "expected_days": int(row.expected_days),
                        "analysis_value": nullable(analysis.loc[stamp]), "final_days": int(row.valid_days), "late_days": 0,
                        "quality": "missing" if pd.isna(row.value) else "final"} for stamp, row in frame.iterrows()],
            "trend": statistics, "significant": statistics["ols"]["significant"] if statistics else None,
            "meta": {"provider": provider, "product": product, "source": f"{product} via NASA GES DISC (earthaccess)",
                     "units": "°C", "original_units": "K", "cached": False, "frequency": parameters.frequency,
                     "remove_seasonality": parameters.remove_seasonality,
                     "start_date": max(start, series.index[0]).date(),
                     "end_date": min(end, series.index[-1] + (pd.offsets.MonthEnd(0) if scale == "monthly" else pd.Timedelta(0))).date(),
                     "n": int(analysis.notna().sum()), "displayed_periods": int(raw.notna().sum()),
                     "late_from": None, "preliminary_days": 0, "observed_days": observed,
                     "missing_days": total - observed, "coverage": observed / total if total else 0.0,
                     "coverage_basis": "calendar days represented by complete temperature periods", **spatial},
            "warnings": warnings,
            "descriptive": {"total_mm": None, "mean_mm": None, "max_mm": None,
                            "max_date": complete.idxmax().date() if len(complete) else None,
                            "mean_c": nullable(complete.mean()) if len(complete) else None,
                            "min_c": nullable(complete.min()) if len(complete) else None,
                            "max_c": nullable(complete.max()) if len(complete) else None,
                            "min_date": complete.idxmin().date() if len(complete) else None,
                            "complete_periods": len(complete), "includes_preliminary": False, "area_km2": area},
        }


def climograph(precipitation: pd.Series, temperature: pd.Series, start: date, end: date) -> dict:
    """Mean rain (mm/month) and temperature (°C) per calendar month over the months both cover in the window."""
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    both = pd.DataFrame({"p": precipitation, "t": temperature}).dropna()
    both = both[(both.index >= first) & ((both.index + pd.offsets.MonthEnd(0)) <= last)]
    months = sorted(set(both.index.month))
    if len(both) < 12 or len(months) < 12:
        span = f"{both.index[0]:%Y-%m} to {both.index[-1]:%Y-%m}" if len(both) else "none"
        return {"enough": False, "months_available": len(both), "span": span,
                "message": ("A climograph needs every calendar month at least once: choose at least 12 complete months "
                            f"where monthly rain and temperature overlap (1998-01 to 2025-09). This window has "
                            f"{len(both)} month{'s' if len(both) != 1 else ''} with both ({span}).")}
    groups = both.groupby(both.index.month)
    rows = [{"month": int(m), "precipitation_mm": round(float(g.p.mean()), 1), "temperature_c": round(float(g.t.mean()), 2),
             "temperature_min_c": round(float(g.t.min()), 2), "temperature_max_c": round(float(g.t.max()), 2),
             "years": int(len(g))} for m, g in groups]
    return {"enough": True, "months": rows, "years": int(both.index.year.nunique()),
            "span": f"{both.index[0]:%Y-%m} to {both.index[-1]:%Y-%m}",
            "annual_precipitation_mm": round(float(sum(r["precipitation_mm"] for r in rows)), 0),
            "annual_temperature_c": round(float(np.mean([r["temperature_c"] for r in rows])), 1),
            "wettest_month": int(max(rows, key=lambda r: r["precipitation_mm"])["month"]),
            "warmest_month": int(max(rows, key=lambda r: r["temperature_c"])["month"]),
            "products": "GPM_3IMERGM_07 (monthly rain) + MERRA-2 M2TMNXSLV (monthly temperature)",
            "note": ("Few years: this describes those years, not a long-term normal." if both.index.year.nunique() < 10
                     else "Monthly means over the selected years.")}
