"""Temperature and combined temperature × precipitation measures: methods on synthetic data with a
known answer, API wiring, and checks on the bundled MERRA-2 files when present."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.measures import temperature as T
from app.measures.catalog import CATALOG

API = Path(__file__).resolve().parents[1]
REAL_TEMP, REAL_IMERG = API / "data" / "merra2", API / "data" / "imerg"
MONTHS = pd.date_range("1998-01-01", "2025-12-01", freq="MS")
SEASONAL = 20 + 6 * np.sin(2 * np.pi * (MONTHS.month.to_numpy() - 4) / 12)


def ar1(n, phi, rng):
    e = np.empty(n)
    e[0] = rng.standard_normal()
    for i in range(1, n):
        e[i] = phi * e[i - 1] + np.sqrt(1 - phi ** 2) * rng.standard_normal()
    return e


def monthly_pair(coupling=0.0, warming=0.0, drying=0.0, seed=0):
    """Temperature (°C) and rain (mm) whose anomalies share `coupling` (negative = drier is hotter)."""
    rng = np.random.default_rng(seed)
    years = (MONTHS - MONTHS[0]).days.to_numpy() / 365.25
    shared = ar1(len(MONTHS), 0.3, rng)
    noise_t = coupling * shared + np.sqrt(1 - coupling ** 2) * ar1(len(MONTHS), 0.5, rng)
    temp = SEASONAL + 0.8 * noise_t + warming * years
    wet = 30 + 120 * np.isin(MONTHS.month, [6, 7, 8, 9])
    gamma = np.random.default_rng(seed + 1).gamma(6, 1 / 6, len(MONTHS))
    rain = wet * gamma * np.exp(0.35 * shared) * np.clip(1 - drying * years, 0.2, None)
    return pd.Series(temp, index=MONTHS), pd.Series(rain, index=MONTHS)


def sources(temp, rain, tdaily=None, pdaily=None):
    return T.Sources(lambda place, variable=None: (temp, "Synthetic"),
                     lambda place, variable="t2m_max": (tdaily[variable], "Synthetic"),
                     lambda place, variable=None: (rain, "Synthetic"),
                     lambda place: (pdaily, "Synthetic"))


PLACE = {"type": "region", "code": "00"}


# --- Helpers ------------------------------------------------------------------
def test_monthly_z_is_standardized_against_the_reference():
    temp, _ = monthly_pair()
    anomaly, z = T.monthly_z(temp)
    ref = z["1998":"2020"]
    assert abs(ref.mean()) < 1e-9
    assert ref.groupby(ref.index.month).std(ddof=1).sub(1).abs().max() < 1e-9
    with pytest.raises(ValueError, match="10 years"):
        T.monthly_z(temp["2015":])


def test_effective_n_and_wilson():
    assert T.effective_n(100, 0.5) == pytest.approx(100 / 3)
    assert T.effective_n(100, -0.2) == 100  # negative persistence never inflates n
    low, high = T.wilson(0.2, 50)
    assert low < 20 < high


def test_detrending_removes_a_shared_trend_but_keeps_coupling():
    temp, rain = monthly_pair(coupling=0.0, warming=0.08, drying=0.02, seed=3)
    result = T.heat_rain_corr(sources(temp, rain), PLACE)
    assert result["rho_without_detrending"] < result["rho"] + 0.01  # trends push the raw ρ negative
    assert not result["significant"]
    coupled = T.heat_rain_corr(sources(*monthly_pair(coupling=-0.8, seed=3)), PLACE)
    assert coupled["rho"] < -0.3 and coupled["significant"]
    assert coupled["reading"].startswith(("Moderate", "Strong")) and "drier months are hotter" in coupled["reading"]
    assert coupled["ci95_rho"][0] < coupled["rho"] < coupled["ci95_rho"][1]


def test_calendar_percentile_gives_the_nominal_rate_in_base():
    days = pd.date_range("2010-01-01", "2021-12-31")
    rng = np.random.default_rng(0)
    series = pd.Series(25 + 5 * np.sin(2 * np.pi * days.day_of_year / 365.25) + rng.normal(0, 2, len(days)), index=days)
    threshold = T.calendar_threshold(series, 90, list(range(2010, 2022)))
    assert (series > threshold).mean() == pytest.approx(0.10, abs=0.01)
    assert threshold.loc["2012-03-01"] == threshold.loc["2013-03-01"]  # 1 March aligns in leap years


def test_runs_and_dry_stretches():
    assert T.runs(pd.Series([1, 1, 0, 1, 1, 1, np.nan, 1])) == [2, 3, 1]
    precip = pd.Series([5, 0, 0, 0, 0.5, 3, 0, 0, np.nan, 0], index=pd.date_range("2020-01-01", periods=10))
    stretch = T._dry_stretch(precip, 4)
    assert stretch.tolist()[:6] == [0, 1, 1, 1, 1, 0]
    assert stretch.iloc[6:8].tolist() == [0, 0] and np.isnan(stretch.iloc[8])


def test_benjamini_hochberg():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, np.nan])
    assert T.benjamini_hochberg(p).tolist() == [True, True] + [False] * 7


# --- Monthly temperature --------------------------------------------------------
def test_heat_months_detects_warming_and_not_a_stationary_climate():
    warm = T.heat_months(sources(*monthly_pair(warming=0.06)), PLACE, period=(2016, 2025))
    assert warm["hot_month_pct"] > 30 and warm["p_more_than_expected"] < 0.01
    assert warm["effective_n"] < warm["months_evaluated"] / 2  # persistence lowers the effective n
    flat = T.heat_months(sources(*monthly_pair(seed=5)), PLACE, period=(1998, 2020))
    assert 8 < flat["hot_month_pct"] < 24 and flat["p_more_than_expected"] > 0.05


def test_temperature_trend_and_minimum_detectable():
    temp, rain = monthly_pair(warming=0.05)
    result = T.t_trend(sources(temp, rain), PLACE)
    assert result["significant"] and result["sen_c_per_decade"] == pytest.approx(0.5, abs=0.15)
    assert result["ci95_c_per_decade"][0] < result["sen_c_per_decade"] < result["ci95_c_per_decade"][1]
    flat = T.t_trend(sources(*monthly_pair(seed=9)), PLACE, months=[7])
    if not flat.get("significant"):
        assert flat["min_detectable_trend_c_decade"] > 0 and "does NOT prove" in flat["reading"]


def test_anomaly_and_comparisons_are_in_celsius_not_percent():
    temp, rain = monthly_pair(warming=0.05)
    anomaly = T.t_anomaly(sources(temp, rain), PLACE, period=(2025, 2025))
    row = anomaly["by_year"][2025]
    assert row["anomaly_c"] > 0 and row["class"] == "warmer than normal" and row["warmest_since"]
    periods = T.t_compare_periods(sources(temp, rain), PLACE, a=(1998, 2007), b=(2016, 2025))
    assert periods["change_b_minus_a_c"] == pytest.approx(0.05 * 18, abs=0.35)
    assert "change_pct" not in periods and periods["significant"]
    places = T.t_compare_places(T.Sources(lambda p, v=None: (temp + (2 if p["code"] == "01" else 0), "X"),
                                          None, None, None), PLACE, place2={"type": "region", "code": "01"})
    assert places["median_difference_b_minus_a_c"] == 2 and places["years_b_warmer"] == 28


# --- Combined -------------------------------------------------------------------
def test_hot_dry_months_independence_benchmark():
    independent = T.hot_dry_months(sources(*monthly_pair(seed=11)), PLACE)
    assert not independent["significant"]
    lo, hi = independent["permutation_null_p5_p95_pct"]
    assert lo <= independent["expected_if_independent_pct"] <= hi
    coupled = T.hot_dry_months(sources(*monthly_pair(coupling=-0.9, seed=11)), PLACE, scale=1)
    assert coupled["likelihood_factor"] > 1.5 and coupled["significant"]
    assert coupled["compound_pct"] == pytest.approx(100 * len(coupled["compound_months"]) / coupled["months_evaluated"],
                                                    abs=0.1)


def daily_pair(coupled: bool, seed=0):
    days = pd.date_range("2010-01-01", "2021-12-31")
    rng = np.random.default_rng(seed)
    wet_prob = np.where(np.isin(days.month, [6, 7, 8, 9]), 0.5, 0.15)
    rain_state = rng.random(len(days)) < wet_prob
    rain = pd.Series(np.where(rain_state, rng.gamma(2, 6, len(days)), 0.0), index=days)
    dry_streak = (~rain_state).astype(int)
    streak = pd.Series(dry_streak).groupby((dry_streak == 0).cumsum()).cumsum().to_numpy()
    base = 28 + 5 * np.sin(2 * np.pi * (days.day_of_year - 100) / 365.25) + 1.2 * ar1(len(days), 0.6, rng)
    tmax = base + (0.25 * np.minimum(streak, 12) if coupled else 0)
    tdaily = {"t2m_max": pd.Series(tmax, index=days), "t2m_min": pd.Series(tmax - 12, index=days)}
    return tdaily, rain


def test_hot_dry_days_detects_heat_inside_dry_stretches():
    tdaily, rain = daily_pair(coupled=True)
    result = T.hot_dry_days(sources(None, None, tdaily, rain), PLACE, days=5)
    assert result["risk_ratio"] > 1.5 and result["significant"]
    assert result["tmax_anomaly_dry_minus_other_c"] > 0.5
    tdaily, rain = daily_pair(coupled=False, seed=4)
    null = T.hot_dry_days(sources(None, None, tdaily, rain), PLACE, days=5)
    assert null["p_permutation"] > 0.05


def test_daily_heat_measures():
    tdaily, rain = daily_pair(coupled=False)
    src = sources(None, None, tdaily, rain)
    hot = T.hot_days(src, PLACE)
    assert hot["share_pct"] == pytest.approx(10, abs=1.5) and hot["expected_pct"] == 10 and hot["in_base"]
    fixed = T.warm_nights(src, PLACE, temp_threshold=20.0)
    assert fixed["threshold_c"] == 20.0 and fixed["expected_pct"] is None
    waves = T.heat_waves(src, PLACE, min_run=3)
    assert waves["longest_run_days"] >= 3 and set(waves["by_year"]) == set(range(2010, 2022))
    extremes = T.temp_extremes(src, PLACE, months=[6, 7, 8])
    assert extremes["median"]["dtr_c"] == pytest.approx(12)


# --- API wiring -----------------------------------------------------------------
def write_temperature(directory):
    temp, _ = monthly_pair(warming=0.04)
    temp = temp[:"2025-09"]
    data = np.stack([np.stack([temp, temp + 1]), np.stack([temp + 2, temp + 3])], axis=-1).transpose(1, 0, 2)
    coords = {"time": temp.index, "lat": [20.0, 20.5], "lon": [-100.0, -99.375]}
    xr.Dataset({"t2m": (("time", "lat", "lon"), data, {"units": "degC"})}, coords=coords).to_netcdf(
        directory / "merra2_mexico_monthly.nc")
    xr.Dataset({"t2m": (("region", "time"), np.stack([temp, temp + 1]), {"units": "degC"})},
               coords={"region": ["00", "01"], "time": temp.index, "nombre": ("region", ["México", "Aguascalientes"]),
                       "nivel": ("region", ["pais", "estado"]), "cve_ent": ("region", ["00", "01"]),
                       "area_km2": ("region", [100.0, 10.0])},
               attrs={"method": "cell fraction × cos(lat)"}).to_netcdf(directory / "zonal_monthly.nc")


@pytest.fixture
def temp_client(tmp_path):
    from tests.test_imerg_integration import write_daily, write_monthly
    imerg, merra = tmp_path / "imerg", tmp_path / "merra2"
    imerg.mkdir(), merra.mkdir()
    write_daily(imerg)
    write_monthly(imerg)
    write_temperature(merra)
    settings = Settings(_env_file=None, data_dir=imerg, temperature_dir=merra)
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


def test_catalog_marks_sources_and_missing_daily_temperature(temp_client):
    catalog = {row["id"]: row for row in temp_client.get("/api/v1/measures").json()}
    assert catalog["t_trend"]["available"] and catalog["t_trend"]["variable"] == "temperature"
    assert catalog["heat_rain_corr"]["sources"] == ["temperature_monthly", "precipitation_monthly"]
    assert catalog["heat_rain_corr"]["available_years"] == [1998, 2025]
    assert not catalog["hot_days"]["available"] and "daily MERRA-2" in catalog["hot_days"]["reason"]
    assert catalog["total"]["available"]  # precipitation measures unchanged


def test_temperature_measures_through_the_api(temp_client):
    for measure in ("t_mean", "t_anomaly", "heat_months", "t_trend", "heat_rain_corr", "hot_dry_months"):
        response = temp_client.post("/api/v1/measure", json={"measure": measure, "place": PLACE})
        assert response.status_code == 200, (measure, response.text)
        body = response.json()
        assert body["variable"] in ("temperature", "combined") and "MERRA-2" in body["product"]
    point = temp_client.post("/api/v1/measure", json={"measure": "t_mean", "place": {
        "type": "point", "latitude": 20.4, "longitude": -99.4}}).json()
    assert point["mean_c"] == pytest.approx(point["by_year"]["2000"] - 0 + 0, abs=5)  # served from the grid
    missing = temp_client.post("/api/v1/measure", json={"measure": "hot_days", "place": PLACE})
    assert missing.status_code == 503
    late = temp_client.post("/api/v1/measure", json={"measure": "t_mean", "place": PLACE, "period": [2020, 2026]})
    assert late.status_code == 422 and "monthly MERRA-2 temperature data end on 2025-09" in late.json()["detail"]


def test_negative_temperatures_are_kept():
    from app.providers.local_monthly import weighted_mean
    data = xr.DataArray(np.array([[[-3.0, -1.0]]]), dims=("time", "lat", "lon"),
                        coords={"time": [pd.Timestamp("2020-01-01")]})
    assert weighted_mean(data, np.ones((1, 1, 2)), nonnegative=False).iloc[0] == -2.0
    assert np.isnan(weighted_mean(data, np.ones((1, 1, 2))).iloc[0])  # precipitation rule unchanged


def test_every_temperature_measure_has_an_implementation():
    ids = {k for k, m in CATALOG.items() if m.variable != "precipitation"}
    assert ids == set(T.TEMPERATURE)


# --- Bundled real data ----------------------------------------------------------
@pytest.mark.skipif(not (REAL_TEMP / "merra2_mexico_monthly.nc").exists(), reason="MERRA-2 files not bundled")
def test_real_temperature_measures():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_IMERG, temperature_dir=REAL_TEMP))) as client:
        anomaly = client.post("/api/v1/measure", json={"measure": "t_anomaly", "place": PLACE,
                                                        "period": [2024, 2024]}).json()
        assert anomaly["by_year"]["2024"]["warmest_since"] == "record since 1998"
        trend = client.post("/api/v1/measure", json={"measure": "t_trend", "place": PLACE}).json()
        assert trend["significant"] and 0.2 < trend["sen_c_per_decade"] < 0.8
        sonora = client.post("/api/v1/measure", json={"measure": "heat_rain_corr", "season": "rainy",
                                                       "place": {"type": "region", "code": "26"}}).json()
        assert sonora["rho"] < 0 and sonora["significant"]
        country = client.post("/api/v1/measure", json={"measure": "heat_rain_map", "season": "rainy",
                                                        "place": PLACE}).json()
        # Coverage matches the precipitation map: every IMERG cell with data lies in a compared cell.
        valid = xr.open_dataset(REAL_IMERG / "imerg_mexico_monthly.nc").precipitation.isel(time=-1).notnull()
        vi, vj = np.nonzero(valid.values)
        cells = np.array([[c["lat"], c["lon"]] for c in country["cells"]])
        covered = np.zeros(len(vi), bool)
        for lat, lon in cells:
            covered |= (np.abs(valid.lat.values[vi] - lat) < 0.3) & (np.abs(valid.lon.values[vj] - lon) < 0.3625)
        assert covered.all() and country["n_cells"] > 690


@pytest.mark.skipif(not (REAL_TEMP / "merra2_mexico_daily.nc").exists(), reason="MERRA-2 daily files not bundled")
def test_real_daily_seasons_cut_by_the_record_are_incomplete():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_IMERG, temperature_dir=REAL_TEMP))) as client:
        rainy = client.post("/api/v1/measure", json={"measure": "hot_days", "season": "rainy",
                                                      "place": {"type": "region", "code": "19"}}).json()
        assert rainy["years"] == list(range(2014, 2025))  # 2025 rainy season ends after the data (30 Sep)
        full = client.post("/api/v1/measure", json={"measure": "temp_extremes", "place": PLACE}).json()
        assert set(full["by_year"]) == {str(y) for y in range(2015, 2025)}  # 2014 starts in June, 2025 ends in Sep
        both = client.post("/api/v1/measure", json={"measure": "hot_dry_days", "season": "rainy",
                                                     "place": {"type": "region", "code": "19"}}).json()
        assert both["risk_ratio"] > 1 and both["n_years"] == 11


# --- A | B insights ---------------------------------------------------------------
from app.measures.insights import GATES, shared_window, verdict  # noqa: E402


def side(variable, place=PLACE, months=range(1, 13), season=None, period=None):
    return {"variable": variable, "place": place, "months": list(months), "season": season, "period": period}


def test_shared_window_intersects_months_years_and_seasons():
    window = shared_window(side("temperature", months=[5, 6, 7, 8], season="rainy", period=(1998, 2010)),
                           side("precipitation", months=[7, 8, 9], season="rainy", period=(2005, 2024)))
    assert window == {"months": [7, 8], "season": "rainy", "period": (2005, 2010)}
    assert shared_window(side("temperature", season="rainy"), side("precipitation", season="dry"))["season"] is None
    with pytest.raises(ValueError, match="no months"):
        shared_window(side("temperature", months=[1]), side("precipitation", months=[7]))
    with pytest.raises(ValueError, match="no years"):
        shared_window(side("temperature", period=(1998, 2000)), side("precipitation", period=(2010, 2020)))


def test_insights_show_only_relevant_tested_significant_links():
    ctx = {"temperature_place": PLACE, "same_place": True}
    strong = {"confidence": "high", "significant": True, "rho": -0.4, "strength": "moderate", "n_years": 25}
    assert verdict("heat_rain_corr", strong, ctx, None)["shown"]
    assert not verdict("heat_rain_corr", {**strong, "rho": -0.05}, ctx, None)["shown"]  # significant but negligible
    assert not verdict("heat_rain_corr", {**strong, "significant": False}, ctx, None)["shown"]
    low = verdict("heat_rain_corr", {**strong, "confidence": "low", "n_years": 5}, ctx, None)
    assert low["relevant"] and not low["shown"] and "5 complete years" in low["reason"]
    fewer = {"confidence": "high", "significant": True, "likelihood_factor": 0.6}
    assert not verdict("hot_dry_months", fewer, ctx, None)["shown"]  # significant in the wrong direction
    point = {"temperature_place": {"type": "point"}, "same_place": True}
    assert verdict("heat_rain_map", None, point, None)["relevant"] is False
    assert verdict("hot_dry_days", None, ctx, "no data")["reason"] == "no data"
    assert set(GATES) == {k for k, m in CATALOG.items() if m.variable == "combined"}


def test_insights_endpoint_pairs_panels_in_either_order(temp_client):
    rain, temp = side("precipitation"), side("temperature")
    forward = temp_client.post("/api/v1/insights", json={"a": temp, "b": rain}).json()
    reverse = temp_client.post("/api/v1/insights", json={"a": rain, "b": temp}).json()
    assert forward["temperature_panel"] == "A" and reverse["temperature_panel"] == "B"
    assert [r["measure_id"] for r in forward["insights"]] == [r["measure_id"] for r in reverse["insights"]]
    by_id = {r["measure_id"]: r for r in forward["insights"]}
    assert by_id["hot_dry_days"]["relevant"] is False and "missing" in by_id["hot_dry_days"]["reason"]
    assert by_id["heat_rain_corr"]["result"]["variable"] == "combined"
    shown = [r["shown"] for r in forward["insights"]]
    assert shown == sorted(shown, reverse=True)  # shown insights come first
    same = temp_client.post("/api/v1/insights", json={"a": temp, "b": temp}).json()
    assert same["applicable"] is False and same["insights"] == []
    disjoint = {"a": side("temperature", months=[1]), "b": side("precipitation", months=[2])}
    assert temp_client.post("/api/v1/insights", json=disjoint).json()["months"] == [1]  # aligned to A
    assert temp_client.post("/api/v1/insights", json={**disjoint, "align": "own"}).status_code == 422


@pytest.mark.skipif(not (REAL_TEMP / "merra2_mexico_daily.nc").exists(), reason="MERRA-2 files not bundled")
def test_real_insights_across_places():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_IMERG, temperature_dir=REAL_TEMP))) as client:
        nl = {"type": "region", "code": "19"}
        out = client.post("/api/v1/insights", json={
            "a": side("precipitation", nl, [5, 6, 7, 8, 9, 10, 11], "rainy"),
            "b": side("temperature", nl, [5, 6, 7, 8, 9, 10, 11], "rainy")}).json()
        assert {r["measure_id"] for r in out["insights"] if r["shown"]} >= {"heat_rain_corr", "hot_dry_months"}
        apart = client.post("/api/v1/insights", json={
            "a": side("temperature", {"type": "region", "code": "26"}, [6, 7, 8, 9]),
            "b": side("precipitation", {"type": "region", "code": "25"}, [7, 8, 9, 10]), "align": "own"}).json()
        corr = next(r for r in apart["insights"] if r["measure_id"] == "heat_rain_corr")
        assert corr["result"]["place"] == "Temperature: Sonora (26) · Rain: Sinaloa (25)"
        assert next(r for r in apart["insights"] if r["measure_id"] == "heat_rain_map")["relevant"] is False



def test_insights_align_b_to_a_by_default(temp_client):
    other = {"type": "region", "code": "01"}
    a = side("precipitation", months=[5, 6, 7, 8, 9, 10, 11], season="rainy", period=(2000, 2020))
    b = side("temperature", other, months=[6, 7, 8], period=None)
    out = temp_client.post("/api/v1/insights", json={"a": a, "b": b}).json()
    assert out["align"] == "a" and out["same_place"] is True
    assert out["months"] == [5, 6, 7, 8, 9, 10, 11] and out["period"] == [2000, 2020] and out["season"] == "rainy"
    fields = {item["field"]: item for item in out["adjustments"]}
    assert set(fields) == {"place", "months", "years"}
    assert fields["place"] == {"field": "place", "from": "Aguascalientes (01)", "to": "México (00)"}
    own = temp_client.post("/api/v1/insights", json={"a": a, "b": b, "align": "own"}).json()
    assert own["adjustments"] == [] and own["same_place"] is False and own["months"] == [6, 7, 8]
    matched = temp_client.post("/api/v1/insights", json={"a": a, "b": {**a, "variable": "temperature"}}).json()
    assert matched["adjustments"] == []


@pytest.mark.skipif(not (REAL_TEMP / "merra2_mexico_daily.nc").exists(), reason="MERRA-2 daily files not bundled")
def test_real_temperature_map():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_IMERG, temperature_dir=REAL_TEMP))) as client:
        default = client.get("/api/v1/map/temperature").json()
        assert (default["start_date"], default["end_date"]) == ("2025-09-01", "2025-09-30") and default["days"] == 30
        assert len(default["z"]) == len(default["lat"]) == 38 and default["units"] == "°C"
        assert 0 < default["p2"] < default["p98"] < 45
        hot = client.get("/api/v1/map/temperature?start=2024-06-01&end=2024-06-30&stat=max").json()
        cool = client.get("/api/v1/map/temperature?start=2024-06-01&end=2024-06-30&stat=min").json()
        assert hot["p98"] > cool["p98"]
        assert client.get("/api/v1/map/temperature?start=2010-01-01&end=2010-02-01").status_code == 422
        assert client.get("/api/v1/map/temperature?stat=median").status_code == 422


# --- Temperature time series and climograph ------------------------------------------
from app.services.temperature import climograph, daily_frame, monthly_frame  # noqa: E402


def test_temperature_series_average_never_sum():
    days = pd.date_range("2021-01-01", "2021-12-31")
    daily = pd.Series(np.where(days.month <= 6, 10.0, 20.0), index=days)
    monthly = daily_frame(daily, "monthly")
    assert monthly.value.iloc[0] == 10 and monthly.value.iloc[-1] == 20 and monthly.valid_days.iloc[0] == 31
    assert daily_frame(daily, "annual").value.iloc[0] == pytest.approx(daily.mean())
    gappy = daily.copy()
    gappy.iloc[40] = np.nan  # one missing day in February
    assert np.isnan(daily_frame(gappy, "monthly").value.iloc[1])  # incomplete months stay empty
    weekly = daily_frame(daily, "weekly")
    assert np.isnan(weekly.value.iloc[0]) or weekly.valid_days.iloc[0] == 7
    months = pd.Series(np.arange(24, dtype=float), index=pd.date_range("2020-01-01", periods=24, freq="MS"))
    assert monthly_frame(months, "annual").value.tolist() == [5.5, 17.5]


def test_climograph_needs_every_calendar_month():
    index = pd.date_range("2000-01-01", "2002-12-01", freq="MS")
    rain = pd.Series(np.where(index.month.isin([6, 7, 8, 9]), 150.0, 10.0), index=index)
    heat = pd.Series(15 + 8 * np.sin(2 * np.pi * (index.month - 4) / 12), index=index)
    full = climograph(rain, heat, pd.Timestamp("2000-01-01").date(), pd.Timestamp("2002-12-31").date())
    assert full["enough"] and full["years"] == 3 and len(full["months"]) == 12
    assert full["wettest_month"] in (6, 7, 8, 9) and full["annual_precipitation_mm"] == 4 * 150 + 8 * 10
    short = climograph(rain, heat, pd.Timestamp("2001-01-01").date(), pd.Timestamp("2001-06-30").date())
    assert not short["enough"] and short["months_available"] == 6 and "12 complete months" in short["message"]


@pytest.mark.skipif(not (REAL_TEMP / "merra2_mexico_daily.nc").exists(), reason="MERRA-2 files not bundled")
def test_real_temperature_trend_and_climograph():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_IMERG, temperature_dir=REAL_TEMP))) as client:
        nl = {"type": "region", "code": "19"}
        annual = client.post("/api/v1/trend", json={"provider": "local_temperature", "location": nl,
                                                     "start_date": "1998-01-01", "end_date": "2024-12-31",
                                                     "frequency": "annual"}).json()
        assert annual["meta"]["units"] == "°C" and annual["meta"]["n"] == 27
        assert 15 < annual["descriptive"]["mean_c"] < 30 and annual["descriptive"]["total_mm"] is None
        weekly = client.post("/api/v1/trend", json={"provider": "local_temperature_daily", "location": nl,
                                                     "start_date": "2024-01-01", "end_date": "2024-12-31",
                                                     "frequency": "weekly"})
        assert weekly.status_code == 200
        monthly_weekly = client.post("/api/v1/trend", json={"provider": "local_temperature", "location": nl,
                                                             "start_date": "2024-01-01", "end_date": "2024-12-31",
                                                             "frequency": "weekly"})
        assert monthly_weekly.status_code == 422  # weekly needs a daily product
        info = client.get("/api/v1/datasets/temperature?provider=local_temperature").json()
        assert (info["start_date"], info["end_date"], info["units"]) == ("1998-01-01", "2025-09-30", "°C")
        climo = client.post("/api/v1/climograph", json={"place": nl, "start": "1998-01-01", "end": "2024-12-31"}).json()
        assert climo["enough"] and climo["years"] == 27 and climo["place"] == "Nuevo León (19)"
        none = client.post("/api/v1/climograph", json={"place": nl, "start": "2026-01-01", "end": "2026-10-31"}).json()
        assert none["enough"] is False and "message" in none
        assert {m["id"]: m["name"] for m in client.get("/api/v1/measures").json()}["dry_spell"] == "Dry days in a row"
