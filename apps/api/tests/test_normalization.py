from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.providers.base import ProviderError
from app.services.precipitation import aggregate_totals, monthly_from_daily, monthly_from_rates


def test_mm_per_hour_conversion_honors_leap_february_and_zero():
    rows = [{"date": "2000-01-01", "rate_mm_h": 0},
            {"date": "2000-02-01", "rate_mm_h": 1},
            {"date": "2000-03-01", "rate_mm_h": None}]
    frame = monthly_from_rates(rows, date(2000, 1, 1), date(2000, 3, 31))
    assert frame.value.iloc[0] == 0
    assert frame.value.iloc[1] == 696
    assert pd.isna(frame.value.iloc[2])
    assert frame.valid_days.tolist() == [31, 29, 0]


def test_partial_month_rates_do_not_invent_daily_observations():
    frame = monthly_from_rates([{"date": "2000-01-01", "rate_mm_h": 2}],
                               date(2000, 1, 2), date(2000, 1, 31))
    assert frame.value.isna().all()


def test_incomplete_daily_month_is_not_scaled_or_summed_as_complete():
    daily = pd.Series(2.0, index=pd.date_range("2020-01-01", "2020-02-29"))
    daily.iloc[0] = np.nan
    frame = monthly_from_daily(daily)
    assert pd.isna(frame.value.iloc[0])
    assert frame.value.iloc[1] == 58
    assert frame.valid_days.iloc[0] == 30


def test_annual_totals_require_twelve_complete_months():
    rows = [{"date": str(stamp.date()), "rate_mm_h": 1}
            for stamp in pd.date_range("2000-01-01", "2001-12-01", freq="MS")]
    monthly = monthly_from_rates(rows, date(2000, 1, 1), date(2001, 12, 31))
    annual = aggregate_totals(monthly, "annual")
    assert annual.value.tolist() == [8784, 8760]
    monthly.iloc[5, monthly.columns.get_loc("value")] = np.nan
    assert pd.isna(aggregate_totals(monthly, "annual").value.iloc[0])


@pytest.mark.parametrize("rows", [
    [{"date": "2000-01-01", "rate_mm_h": -1}],
    [{"date": "2000-01-01", "rate_mm_h": float("inf")}],
    [{"date": "2000-01-02", "rate_mm_h": 1}],
    [{"date": "2000-01-01", "rate_mm_h": 1}] * 2,
])
def test_bad_monthly_provider_data_is_rejected(rows):
    with pytest.raises(ProviderError):
        monthly_from_rates(rows, date(2000, 1, 1), date(2000, 12, 31))
