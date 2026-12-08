"""Daily/weekly views, local monthly product, coastal points, map raster and self-guided measures."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.measures.catalog import CATALOG
from app.measures.methods import _result, in_season, pettitt, spi_class, yearly_totals

REAL_DATA = Path(__file__).resolve().parents[1] / "data" / "imerg"
POINT = {"type": "point", "latitude": 20, "longitude": -100}


def write_daily(directory, sea=False):
    dates = pd.date_range("2021-01-04", "2021-03-28")  # Monday .. Sunday: 12 full weeks
    data = np.broadcast_to(np.array([[2.0, 10.0], [6.0, 14.0]]), (len(dates), 2, 2)).copy()
    if sea:
        data[:, 0, 0] = np.nan  # (20, -100) is sea / masked
    ds = xr.Dataset(
        {"precipitation": (("time", "lat", "lon"), data, {"units": "mm/day"}),
         "is_late": ("time", (dates >= "2021-03-22").astype("int8"))},
        coords={"time": dates, "lat": [20.0, 20.1], "lon": [-100.0, -99.9]},
    )
    ds.to_netcdf(directory / "imerg_mexico_daily_2021.nc")


def write_monthly(directory, years=(1998, 2025)):
    times = pd.date_range(f"{years[0]}-01-01", f"{years[1]}-12-01", freq="MS")
    rng = np.random.default_rng(1)
    base = 50 + 100 * np.isin(times.month, [6, 7, 8, 9]) + rng.gamma(4, 5, len(times))
    data = np.stack([np.stack([base, base * 2]), np.stack([base * 3, base * 4])], axis=-1).transpose(1, 0, 2)
    grid = xr.Dataset(
        {"precipitation": (("time", "lat", "lon"), data, {"units": "mm/month"}),
         "random_error": (("time", "lat", "lon"), data * 0.1, {"units": "mm/month"})},
        coords={"time": times, "lat": [20.0, 20.1], "lon": [-100.0, -99.9]},
        attrs={"source": "synthetic monthly"},
    )
    grid.to_netcdf(directory / "imerg_mexico_monthly.nc")
    zonal = xr.Dataset(
        {"precipitation": (("region", "time"), np.stack([base, base * 2]), {"units": "mm/month"}),
         "random_error": (("region", "time"), np.stack([base, base * 2]) * 0.1)},
        coords={"region": ["00", "01"], "time": times, "nombre": ("region", ["México", "Aguascalientes"]),
                "nivel": ("region", ["pais", "estado"]), "cve_ent": ("region", ["00", "01"]),
                "area_km2": ("region", [100.0, 10.0])},
        attrs={"method": "cell fraction × cos(lat)"},
    )
    zonal.to_netcdf(directory / "zonal_monthly.nc")


@pytest.fixture
def client(tmp_path):
    write_daily(tmp_path)
    write_monthly(tmp_path)
    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path)), raise_server_exceptions=False) as test_client:
        yield test_client


def trend(client, **changes):
    payload = {"provider": "local", "location": POINT, "start_date": "2021-01-04", "end_date": "2021-03-28",
               "frequency": "daily", **changes}
    return client.post("/api/v1/trend", json=payload)


# --- Daily and weekly views ---------------------------------------------------
def test_daily_view_keeps_each_day_and_stops_at_last_final_day(client):
    response = trend(client)
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data["series"]) == 77  # the 7 Late days (from 2021-03-22) are for maps only
    assert data["series"][0]["value"] == 2
    assert data["series"][-1]["date"] == "2021-03-21"
    assert data["series"][-1]["quality"] == "final"
    assert data["meta"]["n"] == 77
    assert data["meta"]["preliminary_days"] == 0
    assert any("last IMERG Final day" in warning for warning in data["warnings"])
    assert data["meta"]["frequency"] == "daily"
    assert any("dry days" in warning for warning in data["warnings"])


def test_weekly_view_sums_complete_monday_weeks(client):
    data = trend(client, frequency="weekly").json()
    assert [row["date"] for row in data["series"][:2]] == ["2021-01-04", "2021-01-11"]
    assert len(data["series"]) == 11
    assert data["series"][0]["value"] == 14
    assert all(row["late_days"] == 0 for row in data["series"])
    assert data["meta"]["n"] == 11


def test_series_with_only_late_dates_explain_maps_only(client):
    response = trend(client, start_date="2021-03-23")
    assert response.status_code == 422
    assert "IMERG Late" in response.json()["detail"] and "2021-03-21" in response.json()["detail"]
    info = client.get("/api/v1/datasets/precipitation").json()
    assert info["final_end"] == "2021-03-21" and info["end_date"] == "2021-03-28"


def test_partial_week_is_not_presented_as_a_weekly_total(client):
    data = trend(client, frequency="weekly", start_date="2021-01-06").json()
    assert data["series"][0]["value"] is None
    assert data["series"][0]["valid_days"] == 5


@pytest.mark.parametrize("changes", [
    {"provider": "earth_engine"}, {"provider": "local_monthly"},
    {"remove_seasonality": True}, {"frequency": "hourly"},
])
def test_daily_view_rejects_unsupported_options(client, changes):
    assert trend(client, **changes).status_code == 422


# --- Coastal points -----------------------------------------------------------
def test_point_on_masked_cell_uses_nearest_cell_with_data(tmp_path):
    write_daily(tmp_path, sea=True)
    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path))) as client:
        data = trend(client, frequency="monthly").json()
        assert data["meta"]["location"]["latitude"] != 20 or data["meta"]["location"]["longitude"] != -100
        assert any("closest cell with data" in warning for warning in data["warnings"])


# --- Local monthly product ----------------------------------------------------
def test_local_monthly_metadata_regions_and_trend(client):
    info = client.get("/api/v1/datasets/precipitation?provider=local_monthly").json()
    assert info["start_date"] == "1998-01-01"
    assert info["end_date"] == "2025-12-31"
    assert info["product"] == "GPM_3IMERGM_07"
    regions = client.get("/api/v1/regions?provider=local_monthly").json()
    assert regions["country"]["code"] == "00"
    assert "INEGI" in regions["source"]
    for location in (POINT, {"type": "region", "code": "01"},
                     {"type": "bbox", "west": -100.05, "south": 19.95, "east": -99.85, "north": 20.15}):
        response = client.post("/api/v1/trend", json={
            "provider": "local_monthly", "location": location, "start_date": "1998-01-01",
            "end_date": "2025-12-31", "frequency": "annual"})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["meta"]["provider"] == "local_monthly"
        assert data["meta"]["n"] == 28
        assert data["meta"]["original_units"] == "mm/month"


def test_local_monthly_excludes_partial_months(client):
    data = client.post("/api/v1/trend", json={
        "provider": "local_monthly", "location": POINT, "start_date": "2020-01-15", "end_date": "2020-03-31"}).json()
    assert data["series"][0]["value"] is None
    assert data["meta"]["n"] == 2
    assert any("partly inside" in warning for warning in data["warnings"])


def test_missing_monthly_files_only_affect_monthly_provider(tmp_path):
    write_daily(tmp_path)
    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path))) as client:
        assert client.get("/api/v1/datasets/precipitation?provider=local_monthly").status_code == 503
        assert trend(client).status_code == 200


# --- Map raster ---------------------------------------------------------------
def test_map_accumulates_days_and_reports_late(client):
    response = client.get("/api/v1/map/precipitation?start=2021-03-15&end=2021-03-28")
    assert response.status_code == 200
    data = response.json()
    assert data["z"] == [[28, 140], [84, 196]]
    assert data["days"] == 14
    assert data["late_days"] == 7
    assert data["late_from"] == "2021-03-22"
    assert client.get("/api/v1/map/precipitation?start=2021-03-28&end=2021-03-01").status_code == 422
    assert client.get("/api/v1/map/precipitation?start=2030-01-01&end=2030-01-31").status_code == 422
    assert client.get("/api/v1/map/precipitation?start=2021-03-01").status_code == 422
    default = client.get("/api/v1/map/precipitation").json()
    assert (default["start_date"], default["end_date"]) == ("2021-02-01", "2021-02-28")


# --- Measures -----------------------------------------------------------------
def test_measure_catalog_reports_years_per_scale(client):
    catalog = {row["id"]: row for row in client.get("/api/v1/measures").json()}
    assert set(catalog) == set(CATALOG)
    assert catalog["trend"]["available_years"] == [1998, 2025]
    assert catalog["wet_days"]["available_years"] == [2021, 2021]


def test_monthly_measures_on_synthetic_data(client):
    for measure in ("total", "pct_normal", "drought", "yoy", "mom", "trend"):
        response = client.post("/api/v1/measure", json={"measure": measure, "place": {"type": "region", "code": "01"},
                                                         "season": "rainy"})
        assert response.status_code == 200, (measure, response.text)
        assert response.json()["confidence"] in ("high", "medium")
    result = client.post("/api/v1/measure", json={"measure": "total", "place": POINT, "months": [6, 7, 8, 9]}).json()
    assert result["n_years"] == 28
    assert result["imerg_random_error_mm"] == pytest.approx(result["mean_mm"] * 0.1, rel=1e-3)


def test_daily_measures_are_descriptive_with_few_years(client):
    result = client.post("/api/v1/measure", json={"measure": "wet_days", "place": POINT, "months": [1, 2]}).json()
    assert result["confidence"] == "unavailable"
    assert result["probability_pct"] == 100
    assert "Late excluded" in result["product"]
    assert result["data_until"].startswith("2021-03-21")


def test_season_label_follows_the_measure_scale(client):
    monthly = client.post("/api/v1/measure", json={"measure": "total", "place": POINT, "season": "rainy"}).json()
    assert monthly["months"] == "Rainy season (May–Nov)"
    dry = client.post("/api/v1/measure", json={"measure": "total", "place": POINT, "season": "dry"}).json()
    assert dry["months"] == "Dry season (Dec–Apr)"
    assert "window_note" not in dry


@pytest.mark.parametrize(("payload", "text"), [
    ({"measure": "total", "place": POINT, "period": [2020, 2026]}, "Use years up to 2025"),
    ({"measure": "total", "place": POINT, "period": [1990, 2000]}, "start in 1998"),
    ({"measure": "compare_periods", "place": POINT, "a": [1998, 2010], "b": [2011, 2030]}, "Period B"),
    ({"measure": "pct_normal", "place": POINT, "baseline": [2000, 2027]}, "Reference period"),
    ({"measure": "wet_days", "place": POINT, "period": [2021, 2022]}, "IMERG Late"),
])
def test_years_outside_final_data_are_explained(client, payload, text):
    response = client.post("/api/v1/measure", json=payload)
    assert response.status_code == 422
    assert text in response.json()["detail"]


@pytest.mark.parametrize("payload", [
    {"measure": "unknown", "place": POINT},
    {"measure": "total", "place": POINT, "months": [13]},
    {"measure": "total", "place": POINT, "months": [1, 1]},
    {"measure": "total", "place": POINT, "period": [2020, 2010]},
    {"measure": "compare_periods", "place": POINT},
    {"measure": "total", "place": {"type": "region", "code": "99"}},
])
def test_invalid_measure_requests_return_422(client, payload):
    assert client.post("/api/v1/measure", json=payload).status_code == 422


def test_low_confidence_hides_significance():
    result = _result("trend", "Somewhere", 5, p_hamed_rao=0.01, significant=True, sen_mm_per_decade=3)
    assert result["confidence"] == "low"
    assert "p_hamed_rao" not in result and "significant" not in result
    assert result["sen_mm_per_decade"] == 3


def test_measure_helpers():
    index = pd.DatetimeIndex(["2020-05-14", "2020-05-15", "2020-11-15", "2020-11-16"])
    assert in_season(index, "rainy").tolist() == [False, True, True, False]
    assert in_season(index, "dry").tolist() == [True, False, False, True]
    monthly = pd.Series(1.0, index=pd.date_range("2019-11-01", "2021-02-01", freq="MS"))
    assert yearly_totals(monthly, [11, 12, 1, 2]).to_dict() == {2020: 4.0, 2021: 4.0}
    assert pettitt(np.r_[np.zeros(10), np.ones(10)])[0] == 9
    assert [spi_class(v) for v in (-2.5, -1.2, 0, 1.7)] == ["extremely dry", "moderately dry", "near normal", "severely wet"]


# --- Bundled real data --------------------------------------------------------
def test_real_monthly_and_measures():
    with TestClient(create_app(Settings(_env_file=None, data_dir=REAL_DATA))) as client:
        info = client.get("/api/v1/datasets/precipitation?provider=local_monthly").json()
        assert (info["start_date"], info["end_date"]) == ("1998-01-01", "2025-09-30")
        data = client.post("/api/v1/trend", json={
            "provider": "local_monthly", "location": {"type": "region", "code": "09"},
            "start_date": "1998-01-01", "end_date": "2024-12-31", "frequency": "annual"}).json()
        assert data["meta"]["n"] == 27
        result = client.post("/api/v1/measure", json={
            "measure": "trend", "place": {"type": "region", "code": "09"}, "season": "rainy"}).json()
        assert result["confidence"] == "high"
        assert "p_hamed_rao" in result
        daily = client.post("/api/v1/measure", json={
            "measure": "dry_spell", "place": {"type": "region", "code": "09"}, "season": "dry"}).json()
        assert daily["n_years"] >= 10
        coast = client.post("/api/v1/trend", json={
            "provider": "local", "location": {"type": "point", "latitude": 20.65, "longitude": -105.25},
            "start_date": "2024-01-01", "end_date": "2024-12-31"})
        assert coast.status_code == 200
