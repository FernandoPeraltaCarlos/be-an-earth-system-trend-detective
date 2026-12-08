"""Statistical measures (adapted from imerg_mexico/measures.py and analysis.py).

Methods follow the shape of rainfall data: many zeros, strong skew, seasonality and persistence.
Rank tests, bootstrap by years/blocks, SPI (gamma) and autocorrelation-corrected trend tests are
used instead of t-tests/OLS on millimetres. Significance is hidden when too few years support it.
"""
import warnings
from typing import Callable

import numpy as np
import pandas as pd
import pymannkendall as mk
from scipy import stats

from app.measures.catalog import (
    ALPHA, BASELINE, CATALOG, CONFIDENCE_NOTE, HEAVY_MM, MIN_YEARS_YEAR_BOOT, SEASONS, WET_MM,
    confidence, month_label,
)

SeriesSource = Callable[..., tuple[pd.Series, str]]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def in_season(index: pd.DatetimeIndex, season: str) -> np.ndarray:
    """Official seasons: rainy 15 May–15 Nov; dry is the exact complement (16 Nov–14 May)."""
    m, d = index.month, index.day
    wet = ((m == 5) & (d >= 15)) | m.isin([6, 7, 8, 9, 10]) | ((m == 11) & (d <= 15))
    return np.asarray(wet if season == "rainy" else ~wet)


def spi_class(value: float) -> str:
    """McKee et al. (1993) categories."""
    for limit, name in ((-2, "extremely dry"), (-1.5, "severely dry"), (-1, "moderately dry")):
        if value <= limit:
            return name
    for limit, name in ((1, "near normal"), (1.5, "moderately wet"), (2, "severely wet")):
        if value < limit:
            return name
    return "extremely wet"


def yearly_totals(monthly: pd.Series, months, how: str = "sum") -> pd.Series:
    """Total (or `how`="mean") of `months` per year (only years with all those months). Seasons
    crossing the year (e.g. Nov–Mar) are assigned to the year in which they end."""
    months = list(months)
    x = monthly[monthly.index.month.isin(months)].dropna()
    wraps = months != sorted(months)
    key = x.index.year + ((x.index.month >= months[0]) & wraps).astype(int) if wraps else x.index.year
    groups = x.groupby(key)
    return groups.agg(how)[groups.size() == len(months)]


def in_years(series: pd.Series, period) -> pd.Series:
    return series[(series.index >= period[0]) & (series.index <= period[1])] if period else series


def boot_ci(x: np.ndarray, fn=np.mean, n=4000, seed=0, digits=1) -> list:
    if len(x) < 3:
        return [None, None]
    rng = np.random.default_rng(seed)
    samples = np.array([fn(rng.choice(x, len(x))) for _ in range(n)])
    return [round(float(np.percentile(samples, 2.5)), digits), round(float(np.percentile(samples, 97.5)), digits)]


def p_round(p: float) -> float:
    """p-value with two significant figures (0.0000012 rather than 0.0)."""
    return float(f"{p:.2g}")


def _block_resample(segments, block, rng):
    """Moving-block bootstrap inside contiguous segments (never crosses from one year to another)."""
    pool = [seg[i:i + block] for seg in segments for i in range(max(1, len(seg) - block + 1))]
    total = sum(len(seg) for seg in segments)
    out, n = [], 0
    while n < total:
        chunk = pool[rng.integers(len(pool))]
        out.append(chunk)
        n += len(chunk)
    return np.concatenate(out)[:total]


def bootstrap_stat(segments, fn, block, n_boot, rng, by_year):
    """by_year=True resamples whole years (interannual variability); otherwise blocks within years."""
    result = np.empty(n_boot)
    for b in range(n_boot):
        if by_year:
            pick = rng.integers(len(segments), size=len(segments))
            result[b] = fn(np.concatenate([segments[i] for i in pick]))
        else:
            result[b] = fn(_block_resample(segments, block, rng))
    return result


def simulate_power(n, beta, cv, phi, sims, rng) -> float:
    """Hamed-Rao power for a relative trend `beta` (fraction of the mean per year) in gamma annual
    totals (coefficient of variation `cv`) with AR(1) `phi` (Gaussian copula)."""
    k = 1 / cv ** 2
    t = np.arange(n) - (n - 1) / 2
    hits = 0
    for _ in range(sims):
        z = np.empty(n)
        z[0] = rng.standard_normal()
        for i in range(1, n):
            z[i] = phi * z[i - 1] + np.sqrt(1 - phi ** 2) * rng.standard_normal()
        x = stats.gamma.ppf(stats.norm.cdf(z), k, scale=1 / k) * np.clip(1 + beta * t, 0.05, None)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            r = mk.hamed_rao_modification_test(x, alpha=ALPHA)
        hits += bool(r.p < ALPHA) and (r.trend == "increasing")
    return hits / sims


def minimum_detectable(n, cv, phi, sims, rng, power=0.8) -> float:
    lo, hi = 0.0, 0.25
    if cv <= 0 or simulate_power(n, hi, cv, phi, sims, rng) < power:
        return np.inf
    for _ in range(7):
        mid = (lo + hi) / 2
        if simulate_power(n, mid, cv, phi, sims, rng) >= power:
            hi = mid
        else:
            lo = mid
    return hi


def pettitt(x: np.ndarray) -> tuple[int, float]:
    n = len(x)
    sign = np.sign(x[None, :] - x[:, None])
    u = np.array([sign[:t + 1, t + 1:].sum() for t in range(n - 1)])
    k = np.abs(u).max()
    return int(np.abs(u).argmax()), float(min(1.0, 2 * np.exp(-6 * k ** 2 / (n ** 3 + n ** 2))))


def spi_series(monthly: pd.Series, scale: int, baseline=BASELINE) -> pd.Series:
    """SPI-k: k-month rolling total; gamma per calendar month fitted to the reference period."""
    acc = monthly.rolling(scale, min_periods=scale).sum()
    out = pd.Series(np.nan, index=acc.index)
    for month in range(1, 13):
        selected = acc.index.month == month
        x = acc[selected]
        ref = x[(x.index.year >= baseline[0]) & (x.index.year <= baseline[1])].dropna().values
        if len(ref) < 10 or (ref > 0).sum() < 3:
            continue
        q = np.mean(ref <= 0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            a, _, sc = stats.gamma.fit(ref[ref > 0], floc=0)
        cdf = q + (1 - q) * stats.gamma.cdf(np.clip(x.values, 0, None), a, scale=sc)
        out[selected] = stats.norm.ppf(np.clip(cdf, 1e-6, 1 - 1e-6))
    return out


def _tercile(value, ref):
    lo, hi = np.percentile(ref, [33.3, 66.7])
    return "below normal" if value < lo else "above normal" if value > hi else "near normal"


def _result(measure_id: str, label: str, n_years: int, **fields) -> dict:
    measure = CATALOG[measure_id]
    level = confidence(n_years, measure)
    out = {"measure": measure.name, "measure_id": measure_id, "place": label, "n_years": n_years,
           "confidence": level, "confidence_note": CONFIDENCE_NOTE[level], "method": measure.method,
           "scale": measure.scale, **fields}
    if measure.caveat:
        out["caveat"] = measure.caveat
    if level in ("low", "unavailable"):  # no significance without power
        for key in [key for key in out if key.startswith("p_") or key == "significant"]:
            out.pop(key)
    return out


def _require(series: pd.Series, minimum: int, what: str):
    if len(series) < minimum:
        raise ValueError(f"Not enough complete years for {what} ({len(series)} available, {minimum} required).")


# ---------------------------------------------------------------------------
# Monthly measures (GPM_3IMERGM_07)
# ---------------------------------------------------------------------------
def m_total(monthly: SeriesSource, place, months=range(1, 13), period=None, **_):
    m, label = monthly(place)
    totals = in_years(yearly_totals(m, months), period)
    _require(totals, 1, "this period")
    error = None
    try:
        e, _ = monthly(place, "random_error")
        error = round(float(in_years(yearly_totals(e, months), period).mean()), 1)
    except (KeyError, ValueError):
        pass
    return _result("total", label, len(totals), months=month_label(months),
                   years=[int(totals.index.min()), int(totals.index.max())],
                   mean_mm=round(float(totals.mean()), 1), median_mm=round(float(totals.median()), 1),
                   ci95_mean_mm=boot_ci(totals.values), min_mm=round(float(totals.min()), 1),
                   max_mm=round(float(totals.max()), 1), imerg_random_error_mm=error,
                   by_year={int(k): round(float(v), 1) for k, v in totals.items()})


def m_pct_normal(monthly: SeriesSource, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    m, label = monthly(place)
    totals = yearly_totals(m, months)
    ref = in_years(totals, baseline)
    _require(ref, 3, "the reference period")
    evaluated = in_years(totals, period)
    median = ref.median()
    rows = {}
    for year, value in evaluated.items():
        drier = totals[(totals.index < year) & (totals <= value)]
        wetter = totals[(totals.index < year) & (totals >= value)]
        record = f"record since {int(totals.index.min())}"
        rows[int(year)] = {
            "total_mm": round(float(value), 1),
            "pct_normal": round(float(100 * value / median), 1) if median > 0 else None,
            "ref_percentile": round(float(stats.percentileofscore(ref.values, value, kind="mean")), 1),
            "class": _tercile(value, ref.values),
            "driest_since": (int(drier.index.max()) if len(drier) else record) if value < median else None,
            "wettest_since": (int(wetter.index.max()) if len(wetter) else record) if value > median else None,
        }
    return _result("pct_normal", label, len(ref), months=month_label(months), baseline=list(baseline),
                   normal_mm=round(float(median), 1),
                   normal_range_p33_p67=[round(float(np.percentile(ref, 33.3)), 1), round(float(np.percentile(ref, 66.7)), 1)],
                   by_year=rows)


def m_drought(monthly: SeriesSource, place, period=None, baseline=BASELINE, scale=3, **_):
    m, label = monthly(place)
    spi = spi_series(m, scale, baseline).dropna()
    ref_years = spi[(spi.index.year >= baseline[0]) & (spi.index.year <= baseline[1])].index.year.nunique()
    evaluated = spi[(spi.index.year >= period[0]) & (spi.index.year <= period[1])] if period else spi
    k, n = int((evaluated <= -1).sum()), len(evaluated)
    if not n:
        raise ValueError("No SPI values in the selected years (the reference fit needs at least 10 years per month).")
    r1 = max(0.0, evaluated.autocorr(1)) if n > 3 else 0.0
    r1 = 0.0 if np.isnan(r1) else r1
    n_eff = max(1.0, n * (1 - r1) / (1 + r1))   # effectively independent months
    p_hat = k / n
    z = 1.96  # Wilson CI on the effective n
    center = (p_hat + z * z / (2 * n_eff)) / (1 + z * z / n_eff)
    half = z * np.sqrt(p_hat * (1 - p_hat) / n_eff + z * z / (4 * n_eff ** 2)) / (1 + z * z / n_eff)
    runs = (evaluated <= -1).astype(int)
    longest = int(runs.groupby((runs == 0).cumsum()).sum().max())
    p0 = stats.norm.cdf(-1)
    p_value = stats.binomtest(int(round(p_hat * n_eff)), int(round(n_eff)), p0, "greater").pvalue
    last = float(evaluated.iloc[-1])
    return _result("drought", label, int(ref_years), scale_months=scale, baseline=list(baseline),
                   months_evaluated=n, effective_n=round(n_eff, 1),
                   drought_probability_pct=round(100 * p_hat, 1),
                   ci95_pct=[round(100 * max(0, center - half), 1), round(100 * min(1, center + half), 1)],
                   expected_pct=round(100 * p0, 1), p_more_than_expected=round(float(p_value), 4),
                   longest_drought_months=longest,
                   last_month={"date": str(evaluated.index[-1].date()), "spi": round(last, 2), "class": spi_class(last)})


def m_yoy(monthly: SeriesSource, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    m, label = monthly(place)
    totals = yearly_totals(m, months)
    ref = in_years(totals, baseline)
    ref_change = (ref / ref.shift(1) - 1).replace([np.inf, -np.inf], np.nan).dropna() * 100
    _require(ref_change, 3, "normal year-over-year changes")
    low, high = np.percentile(ref_change, [10, 90])
    rows = {}
    for year in in_years(totals, period).index:
        if year - 1 not in totals.index or totals[year - 1] <= 0:
            continue
        change = 100 * (totals[year] / totals[year - 1] - 1)
        rows[int(year)] = {"total_mm": round(float(totals[year]), 1), "previous_mm": round(float(totals[year - 1]), 1),
                           "change_pct": round(float(change), 1),
                           "percentile_vs_normal_changes": round(float(stats.percentileofscore(ref_change, change, kind="mean")), 1),
                           "unusual": bool(change < low or change > high)}
    return _result("yoy", label, len(ref_change), months=month_label(months), baseline=list(baseline),
                   normal_change_p10_p90_pct=[round(float(low), 1), round(float(high), 1)], by_year=rows)


def m_mom(monthly: SeriesSource, place, period=None, baseline=BASELINE, **_):
    m, label = monthly(place)
    m = m.dropna()
    ratio = (m / m.shift(1)).where(m.shift(1) > 0)
    ref = ratio[(ratio.index.year >= baseline[0]) & (ratio.index.year <= baseline[1])].dropna()
    ref = ref[ref > 0]
    normal = ref.groupby(ref.index.month).median()  # typical change between those two months
    evaluated = ratio[(ratio.index.year >= period[0]) & (ratio.index.year <= period[1])] if period else ratio.iloc[-12:]
    rows = {}
    for stamp, r in evaluated.dropna().items():
        reference = ref[ref.index.month == stamp.month]
        if stamp.month not in normal.index or r <= 0 or not len(reference):
            continue
        rows[str(stamp.date())[:7]] = {
            "mm": round(float(m[stamp]), 1), "change_pct": round(float(100 * (r - 1)), 1),
            "normal_change_pct": round(float(100 * (normal[stamp.month] - 1)), 1),
            "excess_vs_normal_pct": round(float(100 * (r / normal[stamp.month] - 1)), 1),
            "percentile": round(float(stats.percentileofscore(np.log(reference), np.log(r), kind="mean")), 1)}
    return _result("mom", label, int(ref.index.year.nunique()), baseline=list(baseline), by_month=rows)


def m_trend(monthly: SeriesSource, place, months=range(1, 13), period=None, **_):
    m, label = monthly(place)
    totals = in_years(yearly_totals(m, months), period)
    n = len(totals)
    _require(totals, 3, "a trend")
    out = {"months": month_label(months), "years": [int(totals.index.min()), int(totals.index.max())]}
    if n >= 8:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            hr = mk.hamed_rao_modification_test(totals.values, alpha=ALPHA)
        mean = totals.mean()
        out.update(sen_mm_per_decade=round(10 * hr.slope, 1),
                   sen_pct_per_decade=round(1000 * hr.slope / mean, 1) if mean > 0 else None,
                   p_hamed_rao=p_round(hr.p), significant=bool(hr.p < ALPHA), direction=hr.trend)
        if len(list(months)) > 1:
            selected = m[m.index.month.isin(list(months))]
            selected = selected[selected.index.year.isin(totals.index)]
            seasonal = mk.seasonal_test(selected.values, period=len(list(months)), alpha=ALPHA)
            out["p_seasonal_mk"] = round(float(seasonal.p), 4)
        index, p = pettitt(totals.values)
        out["pettitt"] = {"change_year": int(totals.index[index + 1]), "p": round(p, 4),
                          "note": "an abrupt change near 2014 may be a TRMM→GPM artifact" if p < ALPHA else None}
        if hr.p >= ALPHA and mean > 0:
            cv = float(totals.std() / mean)
            phi = totals.autocorr(1)
            beta = minimum_detectable(n, round(cv, 2), max(0.0, 0.0 if np.isnan(phi) else float(phi)), 200,
                                      np.random.default_rng(0))
            detectable = None if np.isinf(beta) else int(round(1000 * beta))
            out["min_detectable_trend_pct_decade"] = detectable
            out["reading"] = (f"No significant trend. This does NOT prove there is no change: trends smaller than "
                              f"~{detectable} %/decade cannot be detected with {n} years." if detectable is not None else
                              f"No significant trend, and with {n} years even very large trends would go undetected.")
    else:
        out["reading"] = f"Only {n} complete years: the slope and its significance are not computed (minimum 8)."
    return _result("trend", label, n, **out)


def m_compare_periods(monthly: SeriesSource, place, months=range(1, 13), a=None, b=None,
                      how="sum", unit="mm", relative=True, measure_id="compare_periods", digits=1, **_):
    """Rank comparison of yearly values. Precipitation: totals in mm plus % change. Temperature
    (how="mean", unit="c", relative=False): yearly means, shifts in °C only."""
    if not a or not b:
        raise ValueError("Comparing periods requires years a=[start, end] and b=[start, end].")
    m, label = monthly(place)
    totals = yearly_totals(m, months, how)
    first, second = in_years(totals, a).values, in_years(totals, b).values
    if not len(first) or not len(second):
        raise ValueError("Each period needs at least one complete year.")
    n = min(len(first), len(second))
    out = {"months": month_label(months), "a": list(a), "b": list(b), "n_a": len(first), "n_b": len(second),
           f"median_a_{unit}": round(float(np.median(first)), digits),
           f"median_b_{unit}": round(float(np.median(second)), digits)}
    if n >= 3:
        diffs = (second[:, None] - first[None, :]).ravel()
        shift = float(np.median(diffs))  # Hodges-Lehmann
        test = stats.mannwhitneyu(second, first, alternative="two-sided", method="auto")
        cliff = float(np.sign(diffs).mean())
        rng = np.random.default_rng(0)
        boot = [np.median((rng.choice(second, len(second))[:, None] - rng.choice(first, len(first))[None, :]).ravel())
                for _ in range(2000)]
        base = float(np.median(first))
        if relative:
            out.update(change_pct=round(100 * shift / base, 1) if base > 0 else None,
                       ci95_pct=[round(float(100 * np.percentile(boot, 2.5) / base), 1),
                                 round(float(100 * np.percentile(boot, 97.5) / base), 1)] if base > 0 else None)
        out.update(**{f"change_b_minus_a_{unit}": round(shift, digits),
                      f"ci95_{unit}": [round(float(np.percentile(boot, 2.5)), digits),
                                       round(float(np.percentile(boot, 97.5)), digits)]},
                   p_mann_whitney=p_round(test.pvalue), significant=bool(test.pvalue < ALPHA),
                   cliffs_delta=round(cliff, 2),
                   effect_size="negligible" if abs(cliff) < 0.147 else "small" if abs(cliff) < 0.33
                   else "medium" if abs(cliff) < 0.474 else "large")
    return _result(measure_id, label, n, **out)


def m_compare_places(monthly: SeriesSource, place, place2=None, months=range(1, 13), period=None,
                     how="sum", unit="mm", relative=True, measure_id="compare_places", higher="wetter", digits=1, **_):
    if place2 is None:
        raise ValueError("Comparing places requires a second place.")
    m1, label1 = monthly(place)
    m2, label2 = monthly(place2)
    t1, t2 = in_years(yearly_totals(m1, months, how), period), in_years(yearly_totals(m2, months, how), period)
    common = t1.index.intersection(t2.index)
    _require(common, 1, "both places")
    d = (t2[common] - t1[common]).values
    out = {"place_b": label2, "months": month_label(months),
           f"median_a_{unit}": round(float(t1[common].median()), digits),
           f"median_b_{unit}": round(float(t2[common].median()), digits)}
    if len(d) >= 5:
        base = float(t1[common].median())
        ci = [None if c is None else round(c, digits) for c in boot_ci(d, np.median, digits=4)]
        test = stats.wilcoxon(d) if np.any(d != 0) else None
        if relative:
            out.update(difference_pct=round(100 * float(np.median(d)) / base, 1) if base > 0 else None,
                       ci95_pct=[round(100 * c / base, 1) if c is not None and base > 0 else None for c in ci])
        out.update(**{f"median_difference_b_minus_a_{unit}": round(float(np.median(d)), digits), f"ci95_{unit}": ci,
                      f"years_b_{higher}": int((d > 0).sum())}, years_compared=len(d))
        if test is not None:
            out.update(p_wilcoxon=p_round(test.pvalue), significant=bool(test.pvalue < ALPHA))
    return _result(measure_id, label1, len(d), **out)


# ---------------------------------------------------------------------------
# Daily measures (GPM_3IMERGDF_07, Final only)
# ---------------------------------------------------------------------------
def daily_window(daily: SeriesSource, place, months, period, season=None):
    """Daily series with NaN outside the window (full calendar so rolling windows never jump between
    seasons), season-year key, and complete season-years (≥ 90% of days observed)."""
    s, label = daily(place)
    index = s.index
    if season:
        mask, start = in_season(index, season), (11 if season == "dry" else None)
    else:
        months = list(months)
        mask, start = np.asarray(index.month.isin(months)), (months[0] if months != sorted(months) else None)
    # Seasons crossing the year are assigned to the year in which they end.
    key = pd.Series(index.year + ((index.month >= start).astype(int) if start else 0), index=index)
    inside = s.where(mask)
    present = inside.notna().groupby(key).sum()
    expected = pd.Series(mask, index=index).groupby(key).sum()
    good = [int(k) for k in expected.index if expected[k] > 0 and present[k] >= 0.9 * expected[k]
            and (not period or period[0] <= k <= period[1])]
    inside = inside.where(key.isin(good))
    return inside, key, label, good


def _window_label(months, season):
    return SEASONS[season]["daily"] if season else month_label(months)


def m_wet_days(daily: SeriesSource, place, months=range(1, 13), period=None, threshold=WET_MM, season=None, **_):
    s, key, label, years = daily_window(daily, place, months, period, season)
    if not years:
        raise ValueError("No complete Final season-years in the selected period.")
    wet = (s >= threshold).astype(float).where(s.notna())
    segments = [g.dropna().values for _, g in wet.groupby(key) if g.notna().any()]
    by_year = len(years) >= MIN_YEARS_YEAR_BOOT
    boot = bootstrap_stat(segments, np.mean, 7, 2000, np.random.default_rng(0), by_year)
    p = float(wet.mean())
    return _result("wet_days", label, len(years), months=_window_label(months, season), threshold_mm=threshold,
                   probability_pct=round(100 * p, 1),
                   ci95_pct=[round(100 * np.nanpercentile(boot, 2.5), 1), round(100 * np.nanpercentile(boot, 97.5), 1)],
                   expected_days_per_month=round(30.4 * p, 1), years=years,
                   ci_includes_interannual_variability=by_year)


def m_dry_spell(daily: SeriesSource, place, months=range(1, 13), period=None, days=7, season=None, **_):
    s, key, label, years = daily_window(daily, place, months, period, season)
    if not years:
        raise ValueError("No complete Final season-years in the selected period.")
    wet = (s >= WET_MM).astype(float).where(s.notna())
    # Window STARTING on each day; NaN if it leaves the season (never bridges the gap between seasons).
    window = wet[::-1].rolling(days, min_periods=days).sum()[::-1]
    p = float((window == 0).sum() / window.notna().sum()) if window.notna().any() else np.nan
    longest = {}
    for year, group in wet.groupby(key):
        group = group.dropna()
        if len(group):
            dry = (group == 0).astype(int)
            longest[int(year)] = int(dry.groupby((dry == 0).cumsum()).sum().max())
    return _result("dry_spell", label, len(years), months=_window_label(months, season), days=days,
                   dry_window_probability_pct=round(100 * p, 1) if np.isfinite(p) else None,
                   longest_dry_spell_by_year=longest,
                   median_longest_spell=float(np.median(list(longest.values()))) if longest else None)


def m_intensity(daily: SeriesSource, place, months=range(1, 13), period=None, season=None, **_):
    s, key, label, years = daily_window(daily, place, months, period, season)
    if not years:
        raise ValueError("No complete Final season-years in the selected period.")
    rows = {}
    for year, group in s.groupby(key):
        if not group.notna().any():
            continue
        wet = group[group >= WET_MM]
        rows[int(year)] = {"sdii_mm": round(float(wet.mean()), 1) if len(wet) else None,
                           "rx1day_mm": round(float(group.max()), 1),
                           "rx5day_mm": round(float(group.rolling(5).sum().max()), 1),
                           "heavy_days": int((group >= HEAVY_MM).sum())}
    frame = pd.DataFrame(rows).T.astype(float)
    return _result("intensity", label, len(years), months=_window_label(months, season),
                   median=frame.median().round(1).to_dict() if len(frame) else None, by_year=rows)


MONTHLY = {"total": m_total, "pct_normal": m_pct_normal, "drought": m_drought, "yoy": m_yoy, "mom": m_mom,
           "trend": m_trend, "compare_periods": m_compare_periods, "compare_places": m_compare_places}
DAILY = {"wet_days": m_wet_days, "dry_spell": m_dry_spell, "intensity": m_intensity}
