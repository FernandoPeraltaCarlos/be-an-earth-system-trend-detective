"""Temperature and combined temperature × precipitation measures (MERRA-2 + IMERG).

Temperature behaves differently from rainfall: no zeros, roughly Gaussian monthly anomalies
(skew ≈ 0), a strong seasonal cycle, strong persistence (lag-1 ≈ 0.5 between months) and a clear
warming trend. So:
  * standardized anomalies (z per calendar month) replace SPI/gamma;
  * absolute changes in °C replace percentages;
  * hot-day / warm-night exceedances replace wet-day counts;
  * Hamed-Rao Mann-Kendall + Sen slope still apply (the trend is the signal; persistence is corrected);
  * combined measures always compare anomalies, never raw mm vs °C, and detrend before correlating,
    and their tests resample whole years so seasonality and persistence survive.
"""
import warnings
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd
import pymannkendall as mk
from scipy import stats

from app.measures.catalog import (
    ALPHA, BASELINE, HOT_PERCENTILE, HOT_Z, MIN_YEARS_YEAR_BOOT, WET_MM, month_label,
)
from app.measures.methods import (
    _require, _result, _tercile, _window_label, boot_ci, bootstrap_stat, daily_window, in_years,
    m_compare_periods, m_compare_places, p_round, pettitt, spi_series, yearly_totals,
)

P_HOT = float(stats.norm.sf(HOT_Z))  # 15.9 %


@dataclass
class Sources:
    """Series providers for one request. Each returns (series, place label)."""
    temp_monthly: Callable[..., tuple[pd.Series, str]]
    temp_daily: Callable[..., tuple[pd.Series, str]]
    precip_monthly: Callable[..., tuple[pd.Series, str]]
    precip_daily: Callable[..., tuple[pd.Series, str]]
    map_fields: Callable[..., dict] | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def r2(x) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), 2)


def monthly_z(monthly: pd.Series, baseline=BASELINE) -> tuple[pd.Series, pd.Series]:
    """Anomaly (°C) and z per calendar month against the reference mean and standard deviation."""
    ref = monthly[(monthly.index.year >= baseline[0]) & (monthly.index.year <= baseline[1])].dropna()
    groups = ref.groupby(ref.index.month)
    if groups.size().min() < 10 or len(groups) < 12:
        raise ValueError("The reference period needs at least 10 years of every calendar month.")
    mean = groups.mean().reindex(monthly.index.month).to_numpy()
    sd = groups.std(ddof=1).reindex(monthly.index.month).to_numpy()
    anomaly = monthly - mean
    return anomaly, anomaly / sd


def effective_n(n: int, r1: float) -> float:
    r1 = 0.0 if not np.isfinite(r1) else max(0.0, r1)
    return max(1.0, n * (1 - r1) / (1 + r1))


def wilson(p_hat: float, n_eff: float, z: float = 1.96) -> list:
    center = (p_hat + z * z / (2 * n_eff)) / (1 + z * z / n_eff)
    half = z * np.sqrt(p_hat * (1 - p_hat) / n_eff + z * z / (4 * n_eff ** 2)) / (1 + z * z / n_eff)
    return [round(100 * max(0, center - half), 1), round(100 * min(1, center + half), 1)]


def detrend(series: pd.Series) -> pd.Series:
    """Remove a linear trend in time (keeps the index; NaNs stay NaN)."""
    valid = series.dropna()
    if len(valid) < 3:
        return series
    t = (valid.index - valid.index[0]).days.to_numpy(float)
    fit = np.polyfit(t, valid.to_numpy(float), 1)
    out = series.astype(float)
    out[valid.index] = valid.to_numpy(float) - np.polyval(fit, t)
    return out


def spearman_neff(x: pd.Series, y: pd.Series) -> dict:
    """Spearman ρ with a p-value on the effective n (Bretherton et al. 1999: n·(1−r1x·r1y)/(1+r1x·r1y))."""
    rho = float(stats.spearmanr(x, y).statistic)
    r1x, r1y = x.autocorr(1), y.autocorr(1)
    r = (r1x * r1y) if np.isfinite(r1x) and np.isfinite(r1y) else 0.0
    n = len(x)
    n_eff = max(3.0, n * (1 - r) / (1 + r))
    t = rho * np.sqrt((n_eff - 2) / max(1e-12, 1 - rho ** 2))
    return {"rho": rho, "n": n, "n_eff": n_eff, "p": float(2 * stats.t.sf(abs(t), n_eff - 2))}


def year_boot_rho(frame: pd.DataFrame, key: np.ndarray, n_boot=2000, seed=0) -> list:
    """95% CI of Spearman ρ resampling whole years (keeps within-year persistence)."""
    years = np.unique(key)
    if len(years) < MIN_YEARS_YEAR_BOOT:
        return [None, None]
    rng = np.random.default_rng(seed)
    blocks = {y: frame.values[key == y] for y in years}
    rhos = []
    for _ in range(n_boot):
        sample = np.concatenate([blocks[y] for y in rng.choice(years, len(years))])
        if np.ptp(sample[:, 0]) and np.ptp(sample[:, 1]):
            rhos.append(stats.spearmanr(sample[:, 0], sample[:, 1]).statistic)
    return [r2(np.percentile(rhos, 2.5)), r2(np.percentile(rhos, 97.5))]


def strength(rho: float) -> str:
    a = abs(rho)
    return "negligible" if a < 0.1 else "weak" if a < 0.3 else "moderate" if a < 0.5 else "strong"


def calendar_threshold(series: pd.Series, q: float, years) -> pd.Series:
    """Calendar-day q-th percentile (±2-day window pooled over `years`; ETCCDI style), mapped to every day."""
    idx = series.index
    # 366-day calendar: in non-leap years, days after 28 Feb shift by one so 1 March is always day 61.
    doy = idx.day_of_year.to_numpy() + ((~idx.is_leap_year) & (idx.month > 2)).astype(int)
    in_base = np.isin(idx.year, years) & series.notna().to_numpy()
    values = series.to_numpy()
    thresholds = np.full(367, np.nan)
    for d in range(1, 367):
        distance = np.abs(doy - d)
        window = np.minimum(distance, 366 - distance) <= 2
        pool = values[window & in_base]
        if len(pool) >= 20:
            thresholds[d] = np.percentile(pool, q)
    return pd.Series(thresholds[doy], index=idx)


def daily_baseline_years(series: pd.Series, baseline, explicit: bool) -> list[int]:
    years = sorted(set(series.dropna().index.year))
    if explicit:
        years = [y for y in years if baseline[0] <= y <= baseline[1]]
    if len(years) < 3:
        raise ValueError("The daily reference needs at least 3 years with temperature data.")
    return years


def runs(flags: pd.Series) -> list[int]:
    """Lengths of consecutive True runs; NaN breaks a run."""
    out, n = [], 0
    for v in flags.to_numpy():
        if v is True or v == 1.0:
            n += 1
        else:
            if n:
                out.append(n)
            n = 0
    if n:
        out.append(n)
    return out


def _hot_flags(src: Sources, place, variable, months, period, season, percentile, temp_threshold,
               baseline, baseline_explicit):
    """Daily exceedance flags (1/0, NaN outside the window) and context for TX/TN measures."""
    full, _ = src.temp_daily(place, variable)
    s, key, label, years = daily_window(lambda p: src.temp_daily(p, variable), place, months, period, season)
    if not years:
        raise ValueError("No complete season-years with daily temperature in the selected period.")
    if temp_threshold is not None:
        threshold = pd.Series(float(temp_threshold), index=full.index)
        rule = {"threshold_c": temp_threshold}
        expected = None
    else:
        base_years = daily_baseline_years(full, baseline, baseline_explicit)
        threshold = calendar_threshold(full, percentile, base_years)
        rule = {"percentile": percentile, "reference_years": [base_years[0], base_years[-1]],
                "in_base": not baseline_explicit}
        expected = 100 - percentile
    flags = (s > threshold).astype(float).where(s.notna() & threshold.notna())
    return flags, key, label, years, rule, expected, full, threshold


# ---------------------------------------------------------------------------
# Monthly temperature (MERRA-2 M2TMNXSLV)
# ---------------------------------------------------------------------------
def t_mean(src: Sources, place, months=range(1, 13), period=None, **_):
    m, label = src.temp_monthly(place)
    means = in_years(yearly_totals(m, months, "mean"), period)
    _require(means, 1, "this period")
    return _result("t_mean", label, len(means), months=month_label(months),
                   years=[int(means.index.min()), int(means.index.max())],
                   mean_c=r2(means.mean()), median_c=r2(means.median()), ci95_mean_c=boot_ci(means.values, digits=2),
                   min_c=r2(means.min()), max_c=r2(means.max()),
                   by_year={int(k): r2(v) for k, v in means.items()})


def t_anomaly(src: Sources, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    m, label = src.temp_monthly(place)
    means = yearly_totals(m, months, "mean")
    ref = in_years(means, baseline)
    _require(ref, 3, "the reference period")
    normal, sd = float(ref.mean()), float(ref.std(ddof=1))
    rows = {}
    for year, value in in_years(means, period).items():
        anomaly = value - normal
        earlier = means[means.index < year]
        record = f"record since {int(means.index.min())}"
        cooler, warmer = earlier[earlier <= value], earlier[earlier >= value]
        tercile = _tercile(value, ref.values).replace("below", "cooler than").replace("above", "warmer than")
        rows[int(year)] = {
            "mean_c": r2(value), "anomaly_c": r2(anomaly), "z": r2(anomaly / sd) if sd > 0 else None,
            "ref_percentile": round(float(stats.percentileofscore(ref.values, value, kind="mean")), 1),
            "class": tercile,
            "warmest_since": (int(warmer.index.max()) if len(warmer) else record) if anomaly > 0 else None,
            "coolest_since": (int(cooler.index.max()) if len(cooler) else record) if anomaly < 0 else None,
        }
    return _result("t_anomaly", label, len(ref), months=month_label(months), baseline=list(baseline),
                   normal_c=r2(normal), reference_sd_c=r2(sd),
                   normal_range_p33_p67_c=[r2(np.percentile(ref, 33.3)), r2(np.percentile(ref, 66.7))],
                   by_year=rows)


def heat_months(src: Sources, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    m, label = src.temp_monthly(place)
    _, z = monthly_z(m.dropna(), baseline)
    ref_years = int(z[(z.index.year >= baseline[0]) & (z.index.year <= baseline[1])].index.year.nunique())
    window = z[(z.index.year >= period[0]) & (z.index.year <= period[1])] if period else z
    r1 = window.autocorr(1) if len(window) > 3 else 0.0  # persistence of the continuous series
    evaluated = window[window.index.month.isin(list(months))].dropna()
    n = len(evaluated)
    if not n:
        raise ValueError("No months to evaluate in the selected years.")
    n_eff = effective_n(n, r1)
    hot, cold = evaluated >= HOT_Z, evaluated <= -HOT_Z
    p_hot, p_cold = float(hot.mean()), float(cold.mean())
    flags = (window >= HOT_Z).astype(int)
    longest = int(flags.groupby((flags == 0).cumsum()).sum().max())
    by_year = {int(y): int(g.sum()) for y, g in hot.groupby(hot.index.year)}
    last = float(evaluated.iloc[-1])
    return _result("heat_months", label, ref_years, months=month_label(months), baseline=list(baseline),
                   months_evaluated=n, effective_n=round(n_eff, 1),
                   hot_month_pct=round(100 * p_hot, 1), ci95_pct=wilson(p_hot, n_eff),
                   expected_pct=round(100 * P_HOT, 1),
                   p_more_than_expected=p_round(stats.binomtest(int(round(p_hot * n_eff)), int(round(n_eff)),
                                                                P_HOT, "greater").pvalue),
                   cold_month_pct=round(100 * p_cold, 1), cold_ci95_pct=wilson(p_cold, n_eff),
                   longest_hot_run_months=longest, hot_months_by_year=by_year,
                   last_month={"date": str(evaluated.index[-1].date()), "z": r2(last),
                               "class": "hot" if last >= HOT_Z else "cold" if last <= -HOT_Z else "near normal"})


def _gauss_power(n, slope, sd, phi, sims, rng) -> float:
    t = np.arange(n) - (n - 1) / 2
    hits = 0
    for _ in range(sims):
        e = np.empty(n)
        e[0] = rng.standard_normal()
        for i in range(1, n):
            e[i] = phi * e[i - 1] + np.sqrt(1 - phi ** 2) * rng.standard_normal()
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            r = mk.hamed_rao_modification_test(slope * t + sd * e, alpha=ALPHA)
        hits += bool(r.p < ALPHA) and r.trend == "increasing"
    return hits / sims


def min_detectable_slope(n, sd, phi, sims=200, seed=0, power=0.8) -> float:
    """Smallest warming (°C/year) Hamed-Rao detects with 80% power: Gaussian AR(1) noise."""
    rng = np.random.default_rng(seed)
    lo, hi = 0.0, max(0.05, 4 * sd / n)
    if _gauss_power(n, hi, sd, phi, sims, rng) < power:
        return np.inf
    for _ in range(7):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if _gauss_power(n, mid, sd, phi, sims, rng) >= power else (mid, hi)
    return hi


def t_trend(src: Sources, place, months=range(1, 13), period=None, **_):
    m, label = src.temp_monthly(place)
    means = in_years(yearly_totals(m, months, "mean"), period)
    n = len(means)
    _require(means, 3, "a trend")
    out = {"months": month_label(months), "years": [int(means.index.min()), int(means.index.max())]}
    if n < 8:
        out["reading"] = f"Only {n} complete years: the slope and its significance are not computed (minimum 8)."
        return _result("t_trend", label, n, **out)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hr = mk.hamed_rao_modification_test(means.values, alpha=ALPHA)
    years = means.index.to_numpy(float)
    ts = stats.theilslopes(means.values, years)
    out.update(sen_c_per_decade=r2(10 * ts.slope), ci95_c_per_decade=[r2(10 * ts.low_slope), r2(10 * ts.high_slope)],
               change_over_record_c=r2(ts.slope * (years[-1] - years[0])),
               p_hamed_rao=p_round(hr.p), significant=bool(hr.p < ALPHA), direction=hr.trend)
    if len(list(months)) > 1:
        selected = m[m.index.month.isin(list(months))]
        selected = selected[selected.index.year.isin(means.index)]
        out["p_seasonal_mk"] = p_round(mk.seasonal_test(selected.values, period=len(list(months)), alpha=ALPHA).p)
    index, p = pettitt(means.values)
    year = int(means.index[index + 1])
    out["pettitt"] = {"change_year": year, "p": round(p, 4),
                      "note": ("MERRA-2 changes production stream in 2001 and 2011; a change point there may be an "
                               "artifact." if p < ALPHA and year in (2000, 2001, 2002, 2010, 2011, 2012) else None)}
    if hr.p >= ALPHA:
        residual = means - np.polyval(np.polyfit(years, means.values, 1), years)
        phi = residual.autocorr(1)
        beta = min_detectable_slope(n, float(residual.std(ddof=2)), max(0.0, 0.0 if np.isnan(phi) else float(phi)))
        detectable = None if np.isinf(beta) else r2(10 * beta)
        out["min_detectable_trend_c_decade"] = detectable
        out["reading"] = (f"No significant trend. This does NOT prove there is no change: trends smaller than "
                          f"~{detectable} °C/decade cannot be detected with {n} years." if detectable is not None else
                          f"No significant trend, and with {n} years even large trends would go undetected.")
    return _result("t_trend", label, n, **out)


def t_compare_periods(src: Sources, place, **params):
    return m_compare_periods(src.temp_monthly, place, how="mean", unit="c", relative=False,
                             measure_id="t_compare_periods", digits=2, **params)


def t_compare_places(src: Sources, place, **params):
    return m_compare_places(src.temp_monthly, place, how="mean", unit="c", relative=False,
                            measure_id="t_compare_places", higher="warmer", digits=2, **params)


# ---------------------------------------------------------------------------
# Daily temperature (MERRA-2 M2SDNXSLV, IMERG Final days)
# ---------------------------------------------------------------------------
def _exceedance(measure_id, variable, src, place, months, period, season, percentile, temp_threshold,
                baseline, baseline_explicit):
    flags, key, label, years, rule, expected, _, _ = _hot_flags(
        src, place, variable, months, period, season, percentile, temp_threshold, baseline, baseline_explicit)
    segments = [g.dropna().values for _, g in flags.groupby(key) if g.notna().any()]
    by_year_boot = len(years) >= MIN_YEARS_YEAR_BOOT
    boot = bootstrap_stat(segments, np.mean, 7, 2000, np.random.default_rng(0), by_year_boot)
    counts = flags.groupby(key).sum(min_count=1).dropna()
    counts = counts[counts.index.isin(years)]
    p = float(flags.mean())
    out = dict(months=_window_label(months, season), **rule, share_pct=round(100 * p, 1),
               ci95_pct=[round(100 * np.nanpercentile(boot, 2.5), 1), round(100 * np.nanpercentile(boot, 97.5), 1)],
               expected_pct=expected, expected_days_per_month=round(30.4 * p, 1), years=years,
               days_by_year={int(k): int(v) for k, v in counts.items()},
               ci_includes_interannual_variability=by_year_boot)
    if len(counts) >= 8:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            hr = mk.hamed_rao_modification_test(counts.values, alpha=ALPHA)
        out.update(sen_days_per_decade=round(10 * hr.slope, 1), p_hamed_rao=p_round(hr.p),
                   significant=bool(hr.p < ALPHA))
    return _result(measure_id, label, len(years), **out)


def hot_days(src: Sources, place, months=range(1, 13), period=None, season=None, percentile=HOT_PERCENTILE,
             temp_threshold=None, baseline=BASELINE, baseline_explicit=False, **_):
    return _exceedance("hot_days", "t2m_max", src, place, months, period, season, percentile, temp_threshold,
                       baseline, baseline_explicit)


def warm_nights(src: Sources, place, months=range(1, 13), period=None, season=None, percentile=HOT_PERCENTILE,
                temp_threshold=None, baseline=BASELINE, baseline_explicit=False, **_):
    return _exceedance("warm_nights", "t2m_min", src, place, months, period, season, percentile, temp_threshold,
                       baseline, baseline_explicit)


def heat_waves(src: Sources, place, months=range(1, 13), period=None, season=None, percentile=HOT_PERCENTILE,
               temp_threshold=None, min_run=3, baseline=BASELINE, baseline_explicit=False, **_):
    flags, key, label, years, rule, _, _, _ = _hot_flags(
        src, place, "t2m_max", months, period, season, percentile, temp_threshold, baseline, baseline_explicit)
    rows = {}
    for year, group in flags.groupby(key):
        if int(year) not in years:
            continue
        events = [r for r in runs(group) if r >= min_run]
        rows[int(year)] = {"events": len(events), "event_days": int(sum(events)),
                           "longest_run": int(max(runs(group), default=0))}
    frame = pd.DataFrame(rows).T
    return _result("heat_waves", label, len(years), months=_window_label(months, season), **rule, min_run=min_run,
                   events_per_year_median=float(frame.events.median()),
                   events_per_year_mean=round(float(frame.events.mean()), 2),
                   probability_at_least_one_pct=round(100 * float((frame.events > 0).mean()), 1),
                   longest_run_days=int(frame.longest_run.max()), by_year=rows)


def temp_extremes(src: Sources, place, months=range(1, 13), period=None, season=None, **_):
    tmax, key, label, years = daily_window(lambda p: src.temp_daily(p, "t2m_max"), place, months, period, season)
    tmin, _, _, _ = daily_window(lambda p: src.temp_daily(p, "t2m_min"), place, months, period, season)
    if not years:
        raise ValueError("No complete season-years with daily temperature in the selected period.")
    rows = {}
    for year in years:
        hi, lo = tmax[key == year].dropna(), tmin[key == year].dropna()
        rows[year] = {"txx_c": r2(hi.max()), "tnx_c": r2(lo.max()), "tnn_c": r2(lo.min()),
                      "dtr_c": r2((hi - lo.reindex(hi.index)).mean())}
    frame = pd.DataFrame(rows).T.astype(float)
    return _result("temp_extremes", label, len(years), months=_window_label(months, season),
                   median={k: r2(v) for k, v in frame.median().items()},
                   range={k: [r2(frame[k].min()), r2(frame[k].max())] for k in frame}, by_year=rows)


# ---------------------------------------------------------------------------
# Combined temperature × precipitation
# ---------------------------------------------------------------------------
def _paired_monthly(src: Sources, place, baseline):
    t, label = src.temp_monthly(place)
    p, _ = src.precip_monthly(place)
    common = t.dropna().index.intersection(p.dropna().index)
    if len(common) < 36:
        raise ValueError("Temperature and precipitation share fewer than 3 years at this place.")
    t, p = t[common], p[common]
    anomaly, z = monthly_z(t, baseline)
    spi1 = spi_series(p, 1, baseline)
    return t, p, anomaly, z, spi1, label


def heat_rain_corr(src: Sources, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    t, p, anomaly, z, spi1, label = _paired_monthly(src, place, baseline)
    months = list(months)
    frame = pd.DataFrame({"z": z, "spi": spi1}).dropna()
    if period:
        frame = frame[(frame.index.year >= period[0]) & (frame.index.year <= period[1])]
    # Detrend over the continuous series, then keep the chosen months.
    detr = pd.DataFrame({"z": detrend(frame.z), "spi": detrend(frame.spi)})
    detr = detr[detr.index.month.isin(months)]
    n_years = int(detr.index.year.nunique())
    if len(detr) < 12:
        raise ValueError("Fewer than 12 paired months in the selected months and years.")
    monthly_test = spearman_neff(detr.z, detr.spi)
    raw = frame[frame.index.month.isin(months)]
    # Response: °C anomaly per 10% rain deficit (precipitation as % of the calendar-month reference median).
    ref = p[(p.index.year >= baseline[0]) & (p.index.year <= baseline[1])]
    pct = 100 * p / ref.groupby(ref.index.month).median().reindex(p.index.month).to_numpy()
    pair = pd.DataFrame({"a": anomaly, "pct": pct}).loc[detr.index].replace([np.inf, -np.inf], np.nan).dropna()
    response = -10 * float(stats.theilslopes(pair.a, pair.pct).slope) if len(pair) >= 12 else None
    # One pair per year: seasonal mean temperature vs seasonal total rain (both detrended).
    yt, yp = yearly_totals(t, months, "mean"), yearly_totals(p, months, "sum")
    common = in_years(yt, period).index.intersection(yp.index)
    seasonal = None
    if len(common) >= 8:
        a, b = detrend(_as_dated(yt[common])), detrend(_as_dated(yp[common]))
        s = spearman_neff(a, b)
        seasonal = {"rho": r2(s["rho"]), "years": len(common), "p": p_round(s["p"]),
                    "significant": bool(s["p"] < ALPHA)}
    rho = monthly_test["rho"]
    direction = "drier months are hotter" if rho < 0 else "wetter months are hotter"
    result = _result(
        "heat_rain_corr", label, n_years, months=month_label(months), baseline=list(baseline),
        rho=r2(rho), ci95_rho=year_boot_rho(detr, detr.index.year.to_numpy()), months_paired=monthly_test["n"],
        effective_n=round(monthly_test["n_eff"], 1), p_spearman=p_round(monthly_test["p"]),
        significant=bool(monthly_test["p"] < ALPHA), strength=strength(rho),
        rho_without_detrending=r2(stats.spearmanr(raw.z, raw.spi).statistic),
        response_c_per_10pct_less_rain=r2(response), seasonal_pairs=seasonal,
        reading=(f"{strength(rho).capitalize()} link: {direction} (ρ = {rho:.2f})."
                 if monthly_test["p"] < ALPHA else f"No significant link in these months (ρ = {rho:.2f})."))
    if seasonal and result["confidence"] in ("low", "unavailable"):
        seasonal.pop("p"), seasonal.pop("significant")
    return result


def _as_dated(yearly: pd.Series) -> pd.Series:
    return pd.Series(yearly.values, index=pd.to_datetime([f"{y}-07-01" for y in yearly.index]))


def _permute_years(hot: pd.Series, dry: pd.Series, key, n_perm=2000, seed=0) -> tuple[int, float, np.ndarray]:
    """Observed compound count and one-sided p, pairing each year (or season-year `key`) of `hot` with
    a shuffled year of `dry`. Whole years move together, so seasonality and persistence are kept;
    positions are aligned within the year (a leap day at the end is dropped when lengths differ)."""
    key = np.asarray(key)
    years = np.unique(key)
    h = {y: hot.to_numpy()[key == y] for y in years}
    d = {y: dry.to_numpy()[key == y] for y in years}
    observed = int(sum((h[y] & d[y]).sum() for y in years))
    rng = np.random.default_rng(seed)
    counts = np.empty(n_perm)
    for i in range(n_perm):
        shuffled = rng.permutation(years)
        counts[i] = sum((h[a][:min(len(h[a]), len(d[b]))] & d[b][:min(len(h[a]), len(d[b]))]).sum()
                        for a, b in zip(shuffled, years))
    return observed, float((1 + (counts >= observed).sum()) / (1 + n_perm)), counts


def hot_dry_months(src: Sources, place, months=range(1, 13), period=None, baseline=BASELINE, scale=3, **_):
    t, p, _, z, _, label = _paired_monthly(src, place, baseline)
    spi = spi_series(p, scale, baseline)
    frame = pd.DataFrame({"z": z, "spi": spi}).dropna()
    frame = frame[frame.index.month.isin(list(months))]
    if period:
        frame = frame[(frame.index.year >= period[0]) & (frame.index.year <= period[1])]
    n = len(frame)
    if n < 12:
        raise ValueError("Fewer than 12 months with both temperature and SPI in the selected window.")
    hot, dry = frame.z >= HOT_Z, frame.spi <= -1
    observed, p_perm, null = _permute_years(hot, dry, frame.index.year)
    p_hot, p_dry = float(hot.mean()), float(dry.mean())
    expected = p_hot * p_dry
    compound = frame[hot & dry]
    years = int(frame.index.year.nunique())
    return _result("hot_dry_months", label, years, months=month_label(months), baseline=list(baseline),
                   spi_scale_months=scale, months_evaluated=n,
                   compound_pct=round(100 * observed / n, 1), hot_pct=round(100 * p_hot, 1),
                   dry_pct=round(100 * p_dry, 1), expected_if_independent_pct=round(100 * expected, 1),
                   likelihood_factor=r2(observed / n / expected) if expected > 0 else None,
                   permutation_null_p5_p95_pct=[round(100 * np.percentile(null, 5) / n, 1),
                                                round(100 * np.percentile(null, 95) / n, 1)],
                   p_more_than_independent=p_round(p_perm), significant=bool(p_perm < ALPHA),
                   compound_months=[{"date": str(i.date())[:7], "z": r2(r.z), "spi": r2(r.spi)}
                                    for i, r in compound.iterrows()],
                   compound_by_year={int(y): int(g.sum()) for y, g in (hot & dry).groupby(frame.index.year)})


def _dry_stretch(precip: pd.Series, days: int) -> pd.Series:
    """1 for days inside a run of ≥ `days` consecutive dry days (< 1 mm), computed on the full series."""
    dry = (precip < WET_MM).astype(float).where(precip.notna())
    group = (dry != 1).cumsum()
    length = dry.groupby(group).transform("sum")
    return ((dry == 1) & (length >= days)).astype(float).where(precip.notna())


def hot_dry_days(src: Sources, place, months=range(1, 13), period=None, season=None, percentile=HOT_PERCENTILE,
                 temp_threshold=None, days=7, baseline=BASELINE, baseline_explicit=False, **_):
    flags, key, label, years, rule, _, tmax, threshold = _hot_flags(
        src, place, "t2m_max", months, period, season, percentile, temp_threshold, baseline, baseline_explicit)
    precip, _ = src.precip_daily(place)
    stretch = _dry_stretch(precip, days).reindex(flags.index)
    clim = calendar_threshold(tmax, 50, sorted(set(tmax.dropna().index.year)))  # calendar-day median Tmax
    anomaly = (tmax - clim).reindex(flags.index)
    frame = pd.DataFrame({"hot": flags, "dry": stretch, "anom": anomaly, "key": key}).dropna()
    if frame.dry.sum() < 5 or (1 - frame.dry).sum() < 5:
        raise ValueError("Too few days inside (or outside) dry stretches in this window to compare.")
    in_dry, other = frame[frame.dry == 1], frame[frame.dry == 0]
    p_in, p_out = float(in_dry.hot.mean()), float(other.hot.mean())
    ratio = p_in / p_out if p_out > 0 else None
    rng = np.random.default_rng(0)
    groups = {y: g for y, g in frame.groupby("key")}
    keys = list(groups)
    boot = []
    if len(keys) >= MIN_YEARS_YEAR_BOOT:
        for _ in range(2000):
            sample = pd.concat([groups[k] for k in rng.choice(keys, len(keys))])
            a, b = sample[sample.dry == 1].hot.mean(), sample[sample.dry == 0].hot.mean()
            if b > 0:
                boot.append(a / b)
    # Permutation: pair each season-year of temperature with another season-year of rainfall.
    observed, p_perm, _ = _permute_years(frame.hot.astype(bool), frame.dry.astype(bool), frame.key)
    return _result("hot_dry_days", label, len(set(frame.key)), months=_window_label(months, season), **rule,
                   dry_stretch_days=days, days_in_dry_stretches=int(len(in_dry)), other_days=int(len(other)),
                   hot_in_dry_stretch_pct=round(100 * p_in, 1), hot_otherwise_pct=round(100 * p_out, 1),
                   risk_ratio=r2(ratio),
                   ci95_risk_ratio=[r2(np.percentile(boot, 2.5)), r2(np.percentile(boot, 97.5))] if boot else None,
                   tmax_anomaly_dry_minus_other_c=r2(in_dry.anom.mean() - other.anom.mean()),
                   share_of_hot_days_in_dry_stretches_pct=round(100 * observed / max(1, frame.hot.sum()), 1),
                   share_of_all_days_in_dry_stretches_pct=round(100 * frame.dry.mean(), 1),
                   p_permutation=p_round(p_perm), significant=bool(p_perm < ALPHA))


def benjamini_hochberg(p: np.ndarray, q=ALPHA) -> np.ndarray:
    """Benjamini-Hochberg: True where the discovery survives at false-discovery rate q (Wilks 2016)."""
    p = np.asarray(p, float)
    ok = np.isfinite(p)
    order = np.argsort(np.where(ok, p, np.inf))
    m = ok.sum()
    passed = np.zeros(len(p), bool)
    if not m:
        return passed
    ranked = np.where(ok, p, np.inf)[order]
    below = ranked <= q * np.arange(1, len(p) + 1) / m
    if below.any():
        passed[order[:np.max(np.nonzero(below)) + 1]] = True
    return passed & ok


def heat_rain_map(src: Sources, place, months=range(1, 13), period=None, baseline=BASELINE, **_):
    if place["type"] == "point":
        raise ValueError("Map comparison needs an area (region, rectangle or polygon), not a point.")
    if src.map_fields is None:
        raise ValueError("Map comparison is not available.")
    fields = src.map_fields(place)  # temp/precip (time, cell) on the MERRA-2 cells covering the place
    times, t, p, cells, label = fields["time"], fields["temperature"], fields["precipitation"], fields["cells"], fields["label"]
    months = list(months)
    if len(cells) < 4:
        raise ValueError(f"The area covers {len(cells)} MERRA-2 cell(s); the comparison needs at least 4.")
    last_year = int(times[-1].year if times[-1].month == 12 else times[-1].year - 1)
    period = period or (last_year, last_year)
    rows, zt_rows, sp_rows = [], [], []
    for c in range(len(cells)):
        tc, pc = pd.Series(t[:, c], index=times), pd.Series(p[:, c], index=times)
        anomaly, z = monthly_z(tc, baseline)
        spi1 = spi_series(pc, 1, baseline)
        yt = yearly_totals(anomaly, months, "mean")
        yp = yearly_totals(pc, months, "sum")
        ref = in_years(yp, baseline)
        sel_t, sel_p = in_years(yt, period), in_years(yp, period)
        frame = pd.DataFrame({"z": detrend(z), "spi": detrend(spi1)}).dropna()
        frame = frame[frame.index.month.isin(months)]
        test = spearman_neff(frame.z, frame.spi) if len(frame) >= 12 else {"rho": np.nan, "p": np.nan}
        rows.append({"lat": cells[c][0], "lon": cells[c][1], "weight": r2(cells[c][2]),
                     "temp_anomaly_c": r2(sel_t.mean()) if len(sel_t) else None,
                     "rain_pct_normal": round(float(100 * sel_p.mean() / ref.median()), 1)
                     if len(sel_p) and ref.median() > 0 else None,
                     "rho": r2(test["rho"]), "p": p_round(test["p"]) if np.isfinite(test["p"]) else None})
    fdr = benjamini_hochberg(np.array([r["p"] if r["p"] is not None else np.nan for r in rows]))
    for r, ok in zip(rows, fdr):
        r["significant_fdr"] = bool(ok)
    valid = [r for r in rows if r["temp_anomaly_c"] is not None and r["rain_pct_normal"] is not None]
    spatial = (r2(stats.spearmanr([r["temp_anomaly_c"] for r in valid], [r["rain_pct_normal"] for r in valid]).statistic)
               if len(valid) >= 4 else None)
    hot_dry = [r for r in valid if r["temp_anomaly_c"] > 0 and r["rain_pct_normal"] < 100]
    n_years = len(in_years(yearly_totals(pd.Series(t[:, 0], index=times), months, "mean"), baseline))
    return _result("heat_rain_map", label, n_years, months=month_label(months), period=list(period),
                   baseline=list(baseline), cells=rows, n_cells=len(rows),
                   spatial_rho_anomaly_vs_rain=spatial,
                   cells_warmer_and_drier=len(hot_dry), cells_significant_fdr=int(fdr.sum()),
                   grid="MERRA-2 0.5° × 0.625°; IMERG 0.1° remapped into each MERRA-2 cell by shared area")


TEMPERATURE = {"t_mean": t_mean, "t_anomaly": t_anomaly, "heat_months": heat_months, "t_trend": t_trend,
               "t_compare_periods": t_compare_periods, "t_compare_places": t_compare_places,
               "hot_days": hot_days, "warm_nights": warm_nights, "heat_waves": heat_waves,
               "temp_extremes": temp_extremes, "heat_rain_corr": heat_rain_corr, "hot_dry_months": hot_dry_months,
               "hot_dry_days": hot_dry_days, "heat_rain_map": heat_rain_map}
