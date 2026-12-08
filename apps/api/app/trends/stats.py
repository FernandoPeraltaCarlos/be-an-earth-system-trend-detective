import numpy as np
import pandas as pd
import pymannkendall as mk
from scipy import stats


def elapsed_years(index: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((index - index[0]).days, dtype=float) / 365.2425


def analyze(values: pd.Series, seasonal_raw: pd.Series | None = None) -> tuple[dict | None, pd.Series]:
    valid = values.dropna()
    fitted = pd.Series(np.nan, index=values.index)
    if len(valid) < 3:
        return None, fitted
    x = elapsed_years(valid.index)
    y = valid.to_numpy(dtype=float)
    constant = bool(np.all(y == y[0]))
    regression = stats.linregress(x, y) if not constant else None
    slope = float(regression.slope) if regression else 0.0
    intercept = float(regression.intercept) if regression else float(y[0])
    margin = float(stats.t.ppf(0.975, len(y) - 2) * regression.stderr) if regression else 0.0
    p = float(regression.pvalue) if regression else 1.0
    fitted.loc[valid.index] = intercept + slope * x
    test = mk.original_test(y)
    # pymannkendall's slope assumes evenly spaced observations. Use actual
    # elapsed dates for Sen's rate, so missing years never compress time.
    sen = float(stats.theilslopes(y, x).slope) * 10
    result = {
        "ols": {
            "slope_per_decade": slope * 10,
            "confidence_interval_95": [(slope - margin) * 10, (slope + margin) * 10],
            "p_value": p,
            "r_squared": float(regression.rvalue**2) if regression else 0.0,
            "significant": p < 0.05,
        },
        "mann_kendall": {
            "tau": float(test.Tau),
            "p_value": float(test.p),
            "sen_slope_per_decade": sen,
            "significant": bool(test.h),
        },
        "seasonal_mann_kendall": None,
    }
    if seasonal_raw is not None:
        # Align Jan..Dec before reshaping; retain missing months as NaN.
        complete_index = pd.date_range(
            f"{seasonal_raw.index[0].year}-01-01",
            f"{seasonal_raw.index[-1].year}-12-01",
            freq="MS",
        )
        aligned = seasonal_raw.reindex(complete_index)
        seasonal = mk.seasonal_test(aligned.to_numpy(), period=12)
        slopes = []
        for _, group in aligned.dropna().groupby(lambda stamp: stamp.month):
            t = elapsed_years(group.index)
            v = group.to_numpy()
            i, j = np.triu_indices(len(group), k=1)
            slopes.extend(((v[j] - v[i]) / (t[j] - t[i])).tolist())
        result["seasonal_mann_kendall"] = {
            "tau": float(seasonal.Tau),
            "p_value": float(seasonal.p),
            "sen_slope_per_decade": float(np.median(slopes)) * 10,
            "significant": bool(seasonal.h),
        }
    return result, fitted
