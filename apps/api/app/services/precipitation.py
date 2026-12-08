from datetime import date

import numpy as np
import pandas as pd

from app.providers.base import ProviderError


def monthly_from_daily(daily: pd.Series, is_late: pd.Series | None = None) -> pd.DataFrame:
    counts = daily.resample("MS").count()
    total = daily.resample("MS").sum(min_count=1)
    expected = total.index.days_in_month
    flags = is_late.reindex(daily.index, fill_value=False) if is_late is not None else pd.Series(False, index=daily.index)
    final = daily.mask(flags)
    final_days = final.resample("MS").count()
    return pd.DataFrame({
        "value": total.where(counts == expected),
        "valid_days": counts.astype(int), "expected_days": expected,
        "analysis_value": final.resample("MS").sum(min_count=1).where(final_days == expected),
        "final_days": final_days.astype(int), "late_days": (counts - final_days).astype(int),
    })


def short_period_frame(daily: pd.Series, is_late: pd.Series | None, frequency: str) -> pd.DataFrame:
    """Daily values or Monday-based weekly totals; a week counts only with its 7 days observed."""
    flags = is_late.reindex(daily.index, fill_value=False) if is_late is not None else pd.Series(False, index=daily.index)
    final = daily.mask(flags)
    if frequency == "daily":
        return pd.DataFrame({
            "value": daily, "analysis_value": final,
            "valid_days": daily.notna().astype(int), "expected_days": 1,
            "final_days": final.notna().astype(int), "late_days": (daily.notna() & flags).astype(int),
        }, index=daily.index)
    weeks = dict(rule="W-MON", closed="left", label="left")
    counts = daily.resample(**weeks).count()
    final_days = final.resample(**weeks).count()
    return pd.DataFrame({
        "value": daily.resample(**weeks).sum(min_count=1).where(counts == 7),
        "analysis_value": final.resample(**weeks).sum(min_count=1).where(final_days == 7),
        "valid_days": counts.astype(int), "expected_days": 7,
        "final_days": final_days.astype(int), "late_days": (counts - final_days).astype(int),
    })


def monthly_from_rates(rows: list[dict], start: date, end: date) -> pd.DataFrame:
    index = pd.date_range(pd.Timestamp(start).replace(day=1), pd.Timestamp(end).replace(day=1), freq="MS")
    rates = {}
    for row in rows:
        stamp = pd.Timestamp(row["date"])
        if stamp.tzinfo:
            stamp = stamp.tz_convert("UTC").tz_localize(None)
        if stamp.day != 1 or stamp != stamp.normalize() or stamp in rates or stamp not in index:
            raise ProviderError("Expected unique first-of-month timestamps from the monthly provider.")
        value = row["rate_mm_h"]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float, np.number))
            or not np.isfinite(value) or value < 0
        ):
            raise ProviderError("Monthly provider returned an invalid precipitation rate.")
        rates[stamp] = value
    values = pd.Series(rates, dtype=float).reindex(index)
    complete_selection = np.asarray([
        stamp.date() >= start and (stamp + pd.offsets.MonthEnd(0)).date() <= end for stamp in index
    ])
    values = values.where(complete_selection)
    totals = values * index.days_in_month * 24
    days = np.where(values.notna(), index.days_in_month, 0)
    return pd.DataFrame({
        "value": totals, "analysis_value": totals,
        "valid_days": days, "final_days": days, "late_days": 0,
        "expected_days": index.days_in_month,
    }, index=index)


def aggregate_totals(monthly: pd.DataFrame, frequency: str) -> pd.DataFrame:
    monthly = monthly.copy(deep=True)
    if "analysis_value" not in monthly:
        monthly["analysis_value"] = monthly.value
    monthly["analysis_value"] = monthly.analysis_value.where(monthly.value.notna())
    if "final_days" not in monthly:
        monthly["final_days"] = monthly.valid_days
        monthly["late_days"] = 0
    if frequency == "monthly":
        return monthly.copy(deep=True)
    sums = monthly.value.resample("YS").sum(min_count=12)
    return pd.DataFrame({
        "value": sums.where(monthly.value.resample("YS").count() == 12),
        "analysis_value": monthly.analysis_value.resample("YS").sum(min_count=12).where(monthly.analysis_value.resample("YS").count() == 12),
        "valid_days": monthly.valid_days.resample("YS").sum().astype(int),
        "final_days": monthly.final_days.resample("YS").sum().astype(int),
        "late_days": monthly.late_days.resample("YS").sum().astype(int),
        "expected_days": np.where(sums.index.is_leap_year, 366, 365),
    }, index=sums.index)
