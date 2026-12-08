import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.datasets.provenance import make_manifest


REQUEST = {
    "provider": "local",
    "location": {"type": "point", "latitude": 20, "longitude": -100},
    "start_date": "2020-01-01",
    "end_date": "2023-12-31",
    "frequency": "monthly",
    "remove_seasonality": False,
}


@pytest.fixture
def data_dir(tmp_path):
    dates = pd.date_range("2020-01-01", "2023-12-31", freq="D")
    # All days in a month share a known, increasing value.
    month_index = (dates.year - 2020) * 12 + dates.month - 1
    values = np.broadcast_to(
        (10 + month_index.to_numpy())[:, None, None], (len(dates), 2, 2)
    ).astype(float).copy()
    values[:, 1, 1] += 10
    ds = xr.Dataset(
        {"precipitation": (("time", "lat", "lon"), values, {"units": "mm/day"})},
        coords={"time": dates, "lat": [20.0, 21.0], "lon": [-100.0, -99.0]},
        attrs={"source": "synthetic test fixture"},
    )
    ds.to_netcdf(tmp_path / "imerg_mexico_daily_test.nc", engine="netcdf4")
    return tmp_path


@pytest.fixture
def trend_client(data_dir):
    settings = Settings(_env_file=None, data_dir=data_dir)
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


def test_dataset_info_exposes_actual_coverage(trend_client):
    response = trend_client.get("/api/v1/datasets/precipitation?provider=local")
    assert response.status_code == 200
    info = response.json()
    assert info["start_date"] == "2020-01-01"
    assert info["end_date"] == "2023-12-31"
    assert info["available_days"] == 1461
    assert info["units"] == "mm"
    assert info["seasonality_available"] is True


def test_known_increasing_trend(trend_client):
    response = trend_client.post("/api/v1/trend", json=REQUEST)
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data["series"]) == 48
    assert data["series"][0]["value"] == 310
    assert data["meta"]["n"] == 48
    index = pd.date_range("2020-01-01", periods=48, freq="MS")
    elapsed = (index - index[0]).days / 365.2425
    totals = np.arange(10, 58) * index.days_in_month
    assert data["trend"]["ols"]["slope_per_decade"] == pytest.approx(np.polyfit(elapsed, totals, 1)[0] * 10)
    assert data["trend"]["ols"]["p_value"] < 0.05
    assert data["trend"]["ols"]["confidence_interval_95"][0] > 0
    assert data["trend"]["mann_kendall"]["tau"] > 0.9
    assert data["trend"]["mann_kendall"]["sen_slope_per_decade"] > 0
    assert data["significant"] is True
    assert data["meta"]["location"]["latitude"] == 20


def test_region_uses_latitude_weights(trend_client):
    payload = {
        **REQUEST,
        "location": {"type": "bbox", "west": -100.5, "south": 19.5, "east": -98.5, "north": 21.5},
    }
    response = trend_client.post("/api/v1/trend", json=payload)
    assert response.status_code == 200, response.text
    weights = np.cos(np.deg2rad([20, 21]))
    expected = (20 * weights[0] + 30 * weights[1]) / (2 * sum(weights))
    assert response.json()["series"][0]["value"] == pytest.approx(expected * 31)
    assert response.json()["meta"]["n_cells"] == 4


def test_annual_aggregation_sums_complete_months(trend_client):
    response = trend_client.post("/api/v1/trend", json={**REQUEST, "frequency": "annual"})
    assert response.status_code == 200, response.text
    first = response.json()["series"][0]
    weights = pd.date_range("2020-01-01", "2020-12-01", freq="MS").days_in_month
    assert first["value"] == pytest.approx(np.dot(np.arange(10, 22), weights))


def test_seasonality_is_optional_and_returns_both_tests(trend_client):
    response = trend_client.post("/api/v1/trend", json={**REQUEST, "remove_seasonality": True})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["meta"]["remove_seasonality"] is True
    assert data["trend"]["seasonal_mann_kendall"]["p_value"] < 0.05
    assert data["series"][0]["raw_value"] == 310
    assert data["series"][0]["value"] != 310


def test_seasonality_requires_observed_cycles_not_calendar_span(trend_client):
    response = trend_client.post(
        "/api/v1/trend",
        json={**REQUEST, "end_date": "2020-12-31", "remove_seasonality": True},
    )
    assert response.status_code == 422
    assert "two" in response.text.lower()


def test_short_series_has_no_statistics(trend_client):
    response = trend_client.post("/api/v1/trend", json={**REQUEST, "end_date": "2020-02-29"})
    assert response.status_code == 200, response.text
    assert response.json()["trend"] is None
    assert response.json()["significant"] is None
    assert response.json()["warnings"]


def test_dates_are_clipped_with_warning(trend_client):
    response = trend_client.post("/api/v1/trend", json={**REQUEST, "start_date": "2010-01-01"})
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["start_date"] == "2020-01-01"
    assert any("clipped" in warning.lower() for warning in response.json()["warnings"])


@pytest.mark.parametrize(
    "changes",
    [
        {"location": {"type": "point", "latitude": 0, "longitude": 0}},
        {"location": {"type": "point", "latitude": 91, "longitude": -100}},
        {"location": {"type": "bbox", "west": -99, "east": -100, "south": 20, "north": 21}},
        {"location": {"type": "bbox", "west": -180, "east": -99, "south": 20, "north": 21}},
        {"start_date": "2024-01-01"},
        {"start_date": "2010-01-01", "end_date": "2011-01-01"},
        {"start_date": "not-a-date"},
        {"frequency": "hourly"},
        {"frequency": "annual", "remove_seasonality": True},
        {"location": {"type": "polygon"}},
    ],
)
def test_invalid_analysis_requests_return_422(trend_client, changes):
    assert trend_client.post("/api/v1/trend", json={**REQUEST, **changes}).status_code == 422


def test_missing_data_returns_503_without_breaking_health(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path))) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/datasets/precipitation?provider=local").status_code == 503


def test_bundled_real_data_is_continuous_with_marked_late_and_supports_seasonality():
    path = Path(__file__).resolve().parents[1] / "data" / "imerg"
    with TestClient(create_app(Settings(_env_file=None, data_dir=path))) as client:
        info = client.get("/api/v1/datasets/precipitation?provider=local")
        assert info.status_code == 200
        assert info.json()["available_days"] == 4549
        assert info.json()["seasonality_available"] is True
        assert info.json()["available_periods"] == [
            {"start_date": "2014-06-01", "end_date": "2026-11-13"},
        ]
        assert info.json()["late_from"] == "2025-10-01"
        assert info.json()["preliminary_days"] == 409
        assert info.json()["product"] == "GPM_3IMERGDF_07 + GPM_3IMERGDL_07"
        response = client.post(
            "/api/v1/trend",
            json={**REQUEST, "start_date": "2020-10-01", "end_date": "2025-01-31"},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["meta"]["n"] == 52
        assert data["meta"]["missing_days"] == 0
        assert data["warnings"]


@pytest.mark.parametrize("coordinate", ["latitude", "longitude"])
@pytest.mark.parametrize("value", ["1e999", "NaN", "Infinity", "-Infinity"])
def test_nonfinite_coordinates_return_422_and_cors(trend_client, coordinate, value):
    payload = {**REQUEST, "location": {**REQUEST["location"], coordinate: "__value__"}}
    body = json.dumps(payload).replace('"__value__"', value)
    response = trend_client.post(
        "/api/v1/trend", content=body,
        headers={"Content-Type": "application/json", "Origin": "http://localhost:3000"},
    )
    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


@pytest.mark.parametrize(
    "changes",
    [
        {"start_date": "2010-01-01", "end_date": "2013-12-31"},
        {"location": {"type": "point", "latitude": 15, "longitude": -110}},
    ],
)
def test_real_data_outside_coverage_and_open_sea_are_rejected(changes):
    path = Path(__file__).resolve().parents[1] / "data" / "imerg"
    with TestClient(create_app(Settings(_env_file=None, data_dir=path))) as client:
        response = client.post(
            "/api/v1/trend",
            json={**REQUEST, "start_date": "2020-10-01", "end_date": "2025-01-31", **changes},
        )
        assert response.status_code == 422


@pytest.fixture
def zonal_dir(data_dir):
    with xr.open_dataset(data_dir / "imerg_mexico_daily_test.nc") as grid:
        times = grid.time.values.copy()
    values = np.broadcast_to(np.arange(len(times)), (5, len(times))).astype(float).copy()
    values += np.arange(5)[:, None]
    ds = xr.Dataset(
        {"precipitation": (("region", "time"), values, {"units": "mm/day"})},
        coords={
            "region": ["00", "09", "09002", "01", "01001"], "time": times,
            "nombre": ("region", ["México", "Ciudad de México", "Azcapotzalco", "Aguascalientes", "Aguascalientes"]),
            "nivel": ("region", ["pais", "estado", "municipio", "estado", "municipio"]),
            "cve_ent": ("region", ["00", "09", "09", "01", "01"]),
            "area_km2": ("region", [1000.0, 100.0, 10.0, 80.0, 8.0]),
        },
        attrs={"method": "fracción de celda × cos(lat); renormalizado por celdas con dato",
               "boundaries": "INEGI, Marco Geoestadístico"},
    )
    ds.to_netcdf(data_dir / "zonal_series.nc")
    (data_dir / "zonal_provenance.json").write_text(json.dumps(make_manifest(data_dir)))
    return data_dir


@pytest.fixture
def zonal_client(zonal_dir):
    with TestClient(create_app(Settings(_env_file=None, data_dir=zonal_dir))) as client:
        yield client


def test_regions_catalog_uses_netcdf_metadata_and_orders_names(zonal_client):
    response = zonal_client.get("/api/v1/regions?provider=local")
    assert response.status_code == 200
    result = response.json()
    assert result["country"]["code"] == "00"
    assert [state["code"] for state in result["states"]] == ["01", "09"]
    assert result["states"][1]["municipalities"][0]["code"] == "09002"
    assert result["states"][1]["municipalities"][0]["area_km2"] == 10
    assert "INEGI" in result["source"]


@pytest.mark.parametrize("code", ["00", "09", "09002"])
def test_precomputed_regions_share_existing_analysis(zonal_client, code):
    response = zonal_client.post("/api/v1/trend", json={**REQUEST, "location": {"type": "region", "code": code}})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["meta"]["location"]["code"] == code
    assert data["meta"]["location"]["name"]
    assert data["meta"]["location"]["area_km2"] > 0
    assert "fracción" in data["meta"]["location"]["method"]
    assert data["meta"]["n_cells"] is None  # Not supplied by the precalculated file.
    assert "INEGI" in data["meta"]["source"]
    assert data["trend"]["ols"]["slope_per_decade"] > 0
    assert data["series"][0]["value"] == {"00": 15, "09": 16, "09002": 17}[code] * 31


@pytest.mark.parametrize("code", ["99", "99999", "9", 9, "../00"])
def test_region_code_validation(zonal_client, code):
    response = zonal_client.post("/api/v1/trend", json={**REQUEST, "location": {"type": "region", "code": code}})
    assert response.status_code == 422


def test_missing_zonal_does_not_break_grid(trend_client):
    assert trend_client.get("/api/v1/regions?provider=local").status_code == 503
    assert trend_client.post(
        "/api/v1/trend", json={**REQUEST, "location": {"type": "region", "code": "00"}}
    ).status_code == 503
    assert trend_client.get("/api/v1/datasets/precipitation?provider=local").status_code == 200
    assert trend_client.post("/api/v1/trend", json=REQUEST).status_code == 200


@pytest.mark.parametrize("mismatch", ["missing_day", "shifted_dates"])
def test_outdated_zonal_fails_without_affecting_grid(zonal_dir, mismatch):
    path = zonal_dir / "zonal_series.nc"
    with xr.open_dataset(path) as ds:
        changed = (
            ds.isel(time=slice(1, None)) if mismatch == "missing_day"
            else ds.assign_coords(time=ds.time + pd.Timedelta(days=1))
        ).load()
    changed.to_netcdf(path, mode="w")
    with TestClient(create_app(Settings(_env_file=None, data_dir=zonal_dir))) as client:
        response = client.get("/api/v1/regions?provider=local")
        assert response.status_code == 503
        assert "time" in response.text.lower()
        assert client.post("/api/v1/trend", json=REQUEST).status_code == 200
        assert client.post(
            "/api/v1/trend", json={**REQUEST, "location": {"type": "region", "code": "00"}}
        ).status_code == 503


def test_corrupt_zonal_fails_without_breaking_grid(data_dir):
    (data_dir / "zonal_series.nc").write_text("Not a NetCDF file")
    with TestClient(create_app(Settings(_env_file=None, data_dir=data_dir))) as client:
        assert client.get("/api/v1/regions?provider=local").status_code == 503
        assert client.post("/api/v1/trend", json=REQUEST).status_code == 200


@pytest.mark.parametrize("code", ["00", "09", "09002"])
def test_real_inegi_regions_and_seasonality(code):
    path = Path(__file__).resolve().parents[1] / "data" / "imerg"
    with TestClient(create_app(Settings(_env_file=None, data_dir=path))) as client:
        catalog = client.get("/api/v1/regions?provider=local")
        assert catalog.status_code == 200
        assert len(catalog.json()["states"]) == 32
        response = client.post("/api/v1/trend", json={
            **REQUEST, "location": {"type": "region", "code": code},
            "start_date": "2020-10-01", "end_date": "2025-01-31",
            "remove_seasonality": True,
        })
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["meta"]["n"] == 52
        assert result["meta"]["missing_days"] == 0
        assert result["trend"]["seasonal_mann_kendall"] is not None
