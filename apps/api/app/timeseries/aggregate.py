import pandas as pd


def aggregate(daily: pd.Series, frequency: str) -> pd.DataFrame:
    rule = "MS" if frequency == "monthly" else "YS"
    values = daily.resample(rule).mean()
    counts = daily.resample(rule).count()
    periods = values.index.to_period("M" if frequency == "monthly" else "Y")
    expected = (periods.end_time.normalize() - periods.start_time).days + 1
    return pd.DataFrame(
        {"value": values, "valid_days": counts.astype(int), "expected_days": expected},
        index=values.index,
    )


def supports_seasonality(frame: pd.DataFrame) -> bool:
    complete = frame.loc[
        (frame.valid_days == frame.expected_days) & frame.value.notna(), "value"
    ]
    counts = complete.groupby(complete.index.month).count().reindex(range(1, 13), fill_value=0)
    return bool((counts >= 2).all())


def monthly_anomalies(values: pd.Series) -> pd.Series:
    # Exploratory baseline from this sample, not an external climate normal.
    return values - values.groupby(values.index.month).transform("mean")
