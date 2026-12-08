from pathlib import Path
import hashlib
import json
import os

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


REQUEST = {
    "location": {"type": "point", "latitude": 20, "longitude": -100},
    "start_date": "2021-01-01", "end_date": "2023-12-31",
    "frequency": "monthly", "remove_seasonality": False,
}


def write_grid(directory, multiplier=1):
    dates = pd.date_range("2021-01-01", "2023-12-31")
    data = np.broadcast_to(np.array([[2, 10], [6, 14]]) * multiplier, (len(dates), 2, 2)).copy()
    ds = xr.Dataset(
        {"precipitation": (("time", "lat", "lon"), data.astype(float), {"units": "mm/day"}),
         "is_late": ("time", (dates >= "2023-11-01").astype("int8"))},
        coords={"time": dates, "lat": [20.0, 21.0], "lon": [-100.0, -99.0]},
        attrs={"source": "synthetic Final + Late"},
    )
    temporary = directory / "next.nc"
    ds.to_netcdf(temporary)
    temporary.replace(directory / "imerg_mexico_daily_test.nc")


def write_zonal(directory, multiplier=1):
    dates = pd.date_range("2021-01-01", "2023-12-31")
    ds = xr.Dataset(
        {"precipitation": (("region", "time"), np.full((2, len(dates)), 2.0 * multiplier), {"units": "mm/day"})},
        coords={"time": dates, "region": ["00", "01"],
                "nombre": ("region", ["México", "State"]), "nivel": ("region", ["pais", "estado"]),
                "cve_ent": ("region", ["00", "01"]), "area_km2": ("region", [100.0, 10.0])},
        attrs={"method": "cell fraction × cos(lat)", "boundaries": "INEGI test"},
    )
    temporary = directory / "next-zonal.nc"
    ds.to_netcdf(temporary)
    temporary.replace(directory / "zonal_series.nc")
    write_manifest(directory)


def write_manifest(directory):
    grid = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.glob("imerg_mexico_daily_*.nc"))}
    zonal = hashlib.sha256((directory / "zonal_series.nc").read_bytes()).hexdigest()
    (directory / "zonal_provenance.json").write_text(json.dumps({
        "version": 1, "grid_files": grid, "zonal_sha256": zonal,
    }))


@pytest.fixture
def directory(tmp_path):
    write_grid(tmp_path)
    write_zonal(tmp_path)
    return tmp_path


@pytest.fixture
def client(directory):
    with TestClient(create_app(Settings(_env_file=None, data_dir=directory))) as client:
        yield client


def test_default_is_local_and_series_stop_at_last_final_day(client):
    info = client.get("/api/v1/datasets/precipitation").json()
    assert info["provider"] == "local"
    assert info["late_from"] == "2023-11-01"
    assert info["final_end"] == "2023-10-31"
    response = client.post("/api/v1/trend", json=REQUEST)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["meta"]["provider"] == "local"
    assert data["meta"]["end_date"] == "2023-10-31"  # Late (Nov–Dec) is for maps only
    assert data["meta"]["n"] == 34
    assert data["series"][-1]["date"].startswith("2023-10")
    assert data["series"][-1]["value"] == 62
    assert data["series"][-1]["late_days"] == 0
    assert data["series"][-1]["quality"] == "final"
    assert data["meta"]["preliminary_days"] == 0
    assert "last IMERG Final day" in data["warnings"][0]


def test_descriptive_summary_is_raw_precipitation_not_anomalies(client):
    data = client.post("/api/v1/trend", json={**REQUEST, "remove_seasonality": True}).json()
    summary = data["descriptive"]
    assert summary["total_mm"] == 2068  # 1,034 Final days × 2 mm
    assert summary["max_mm"] == 62
    assert summary["max_date"] == "2021-01-01"
    assert summary["complete_periods"] == 34
    assert summary["includes_preliminary"] is False
    assert summary["area_km2"] is None
    assert data["series"][0]["raw_value"] == 62


def test_only_late_dates_are_rejected_with_an_explanation(client):
    response = client.post("/api/v1/trend", json={**REQUEST, "start_date": "2023-11-02", "end_date": "2023-11-15"})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "2023-10-31" in detail and "maps" in detail


def test_fractional_polygon_handles_partial_cells(client):
    geometry = {"type": "Polygon", "coordinates": [[
        [-100.5, 19.5], [-99, 19.5], [-99, 20.5], [-100.5, 20.5], [-100.5, 19.5],
    ]]}
    response = client.post("/api/v1/trend", json={
        **REQUEST, "location": {"type": "polygon", "geometry": geometry, "name": "Test area"},
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["series"][0]["raw_value"] == pytest.approx((2 + 10 * 0.5) / 1.5 * 31)
    assert result["meta"]["n_cells"] == 2
    assert result["descriptive"]["area_km2"] == pytest.approx(1.5 * np.cos(np.deg2rad(20)) * 111.195**2)


@pytest.mark.parametrize("geometry", [
    {"type": "Feature", "geometry": None},
    {"type": "Point", "coordinates": [-100, 20]},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 1], [1, 0], [0, 0]]]},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]},
])
def test_bad_or_outside_polygons_are_rejected(client, geometry):
    assert client.post("/api/v1/trend", json={
        **REQUEST, "location": {"type": "polygon", "geometry": geometry},
    }).status_code == 422


def test_grid_and_zonal_reload_without_restart(client, directory):
    region = {**REQUEST, "location": {"type": "region", "code": "00"}}
    assert client.post("/api/v1/trend", json=region).json()["series"][0]["raw_value"] == 62
    write_grid(directory, multiplier=2)
    assert client.post("/api/v1/trend", json=REQUEST).json()["series"][0]["raw_value"] == 124
    # Equal timestamps alone must not allow an old cached zonal reader after grid replacement.
    assert client.post("/api/v1/trend", json=region).status_code == 503
    write_zonal(directory, multiplier=2)
    assert client.post("/api/v1/trend", json=region).json()["series"][0]["raw_value"] == 124


def test_stale_zonal_is_rejected_before_first_regional_request(client, directory):
    assert client.post("/api/v1/trend", json=REQUEST).status_code == 200
    write_grid(directory, multiplier=2)
    region = {**REQUEST, "location": {"type": "region", "code": "00"}}
    assert client.post("/api/v1/trend", json=region).status_code == 503
    assert client.post("/api/v1/trend", json=REQUEST).status_code == 200


def test_stale_zonal_is_rejected_after_cold_start(directory):
    write_grid(directory, multiplier=2)
    with TestClient(create_app(Settings(_env_file=None, data_dir=directory))) as client:
        region = {**REQUEST, "location": {"type": "region", "code": "00"}}
        assert client.post("/api/v1/trend", json=region).status_code == 503
        assert client.post("/api/v1/trend", json=REQUEST).status_code == 200


def test_missing_provenance_only_blocks_regional_queries(client, directory):
    (directory / "zonal_provenance.json").unlink()
    region = {**REQUEST, "location": {"type": "region", "code": "00"}}
    assert client.post("/api/v1/trend", json=region).status_code == 503
    assert client.post("/api/v1/trend", json=REQUEST).status_code == 200


def test_same_size_in_place_update_with_restored_mtime_is_detected(client, directory):
    region = {**REQUEST, "location": {"type": "region", "code": "00"}}
    assert client.post("/api/v1/trend", json=region).status_code == 200
    path = directory / "imerg_mexico_daily_test.nc"
    before = path.stat()
    replacement = directory / "next-set"
    replacement.mkdir()
    write_grid(replacement, multiplier=2)
    payload = (replacement / path.name).read_bytes()
    assert len(payload) == before.st_size
    path.write_bytes(payload)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns, after.st_ino) == (before.st_size, before.st_mtime_ns, before.st_ino)
    assert client.post("/api/v1/trend", json=region).status_code == 503
    assert client.post("/api/v1/trend", json=REQUEST).json()["series"][0]["raw_value"] == 124


def test_boundaries_are_served_and_compressed(client):
    response = client.get("/api/v1/boundaries/states", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    assert len(response.json()["features"]) == 32
    assert client.get("/api/v1/boundaries/municipalities/09").status_code == 200
    assert client.get("/api/v1/boundaries/municipalities/99").status_code == 404
