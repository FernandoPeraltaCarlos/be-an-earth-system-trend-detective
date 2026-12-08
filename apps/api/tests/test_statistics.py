import numpy as np
import pandas as pd
import pytest

from app.timeseries.aggregate import aggregate, monthly_anomalies, supports_seasonality
from app.trends.stats import analyze, elapsed_years


def test_rates_use_elapsed_time_not_row_number_with_missing_years():
    dates = pd.to_datetime(["2000-01-01", "2001-01-01", "2010-01-01", "2020-01-01"])
    values = pd.Series(2 * elapsed_years(dates) + 5, index=dates)
    result, fitted = analyze(values)
    assert result["ols"]["slope_per_decade"] == pytest.approx(20)
    assert result["mann_kendall"]["sen_slope_per_decade"] == pytest.approx(20)
    np.testing.assert_allclose(fitted, values)


def test_constant_series_has_zero_rate_and_no_significance():
    values = pd.Series(0.0, index=pd.date_range("2020-01-01", periods=36, freq="MS"))
    result, _ = analyze(values, seasonal_raw=values)
    assert result["ols"]["slope_per_decade"] == 0
    assert result["ols"]["confidence_interval_95"] == [0, 0]
    for method in ["ols", "mann_kendall", "seasonal_mann_kendall"]:
        assert result[method]["p_value"] == 1
        assert result[method]["significant"] is False


def test_gaps_are_retained_in_values_and_fitted_line():
    values = pd.Series([1.0, np.nan, 2.0, 3.0], index=pd.date_range("2020-01-01", periods=4, freq="MS"))
    result, fitted = analyze(values)
    assert result is not None
    assert pd.isna(fitted.iloc[1])


def test_two_points_are_not_a_significance_test():
    values = pd.Series([1.0, 2.0], index=pd.date_range("2020-01-01", periods=2, freq="MS"))
    result, fitted = analyze(values)
    assert result is None
    assert fitted.isna().all()


def test_monthly_means_do_not_turn_missing_months_into_zero():
    days = pd.date_range("2020-01-01", "2020-03-31")
    values = pd.Series(2.0, index=days)
    values.loc["2020-02"] = np.nan
    frame = aggregate(values, "monthly")
    assert frame.value.iloc[0] == 2
    assert pd.isna(frame.value.iloc[1])
    assert frame.valid_days.iloc[1] == 0
    assert frame.expected_days.iloc[1] == 29


def test_anomalies_remove_a_repeating_cycle():
    values = pd.Series(np.tile(np.arange(12), 3), index=pd.date_range("2020-01-01", periods=36, freq="MS"))
    assert (monthly_anomalies(values) == 0).all()


def test_missing_calendar_months_do_not_count_as_seasonal_cycles():
    values = pd.Series(1.0, index=pd.date_range("2020-01-01", "2023-12-31"))
    values.loc[values.index.month == 6] = np.nan
    assert supports_seasonality(aggregate(values, "monthly")) is False
