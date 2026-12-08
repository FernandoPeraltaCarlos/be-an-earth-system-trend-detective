from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.earth_engine import EarthEngineTransport
import pandas as pd


PAYLOAD = {
    "provider": "earth_engine",
    "location": {"type": "point", "latitude": 19.4326, "longitude": -99.1332},
    "start_date": "1998-01-01", "end_date": "2024-12-31",
    "frequency": "monthly", "remove_seasonality": False,
}


def test_unconfigured_earth_engine_is_explicit_not_a_silent_local_fallback():
    settings = Settings(_env_file=None, ee_project_id="", ee_credentials_file=None)
    with TestClient(create_app(settings)) as client:
        info = client.get("/api/v1/datasets/precipitation?provider=earth_engine")
        assert info.status_code == 200
        assert info.json()["configured"] is False
        response = client.post("/api/v1/trend", json=PAYLOAD)
        assert response.status_code == 503
        assert "Earth Engine" in response.text
        assert client.get("/api/v1/health").status_code == 200


def test_local_backup_uses_mm_totals_and_excludes_incomplete_years():
    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/trend", json={
            **PAYLOAD, "provider": "local", "start_date": "2020-10-01", "end_date": "2025-01-31",
        })
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta"]["units"] == "mm"
        assert body["meta"]["provider"] == "local"
        assert body["meta"]["product"] == "GPM_3IMERGDF_07"
        annual = client.post("/api/v1/trend", json={
            **PAYLOAD, "provider": "local", "start_date": "2020-10-01", "end_date": "2025-01-31",
            "frequency": "annual",
        }).json()
        assert annual["meta"]["n"] == 4
        assert annual["series"][0]["value"] is None
        assert annual["series"][-1]["value"] is None


def test_default_provider_is_local():
    with TestClient(create_app(Settings(_env_file=None, ee_project_id="", ee_credentials_file=None))) as client:
        body = {key: value for key, value in PAYLOAD.items() if key != "provider"}
        response = client.post("/api/v1/trend", json=body)
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "local"


def test_simulated_earth_engine_is_normalized_cached_and_reuses_raw_series(tmp_path, monkeypatch):
    credentials = tmp_path / "test-key.json"
    credentials.write_text("{}")  # Not usable credentials; network boundary is replaced.
    calls = []
    def fetch(self, geometry, start, end_exclusive, point):
        calls.append((geometry, start, end_exclusive, point))
        return [{"date": str(stamp.date()), "rate_mm_h": 1}
                for stamp in pd.date_range(str(start), str(end_exclusive), freq="MS", inclusive="left")]
    monkeypatch.setattr(EarthEngineTransport, "fetch", fetch)
    settings = Settings(_env_file=None, ee_project_id="test-project", ee_credentials_file=credentials)
    with TestClient(create_app(settings)) as client:
        payload = {**PAYLOAD, "start_date": "2000-01-01", "end_date": "2001-12-31"}
        response = client.post("/api/v1/trend", json=payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["series"][1]["value"] == 696
        assert data["meta"]["units"] == "mm"
        assert data["meta"]["original_units"] == "mm/h"
        assert data["meta"]["provider"] == "earth_engine"
        assert data["meta"]["cached"] is False
        annual = client.post("/api/v1/trend", json={**payload, "frequency": "annual"}).json()
        assert annual["series"][0]["value"] == 8784
        assert annual["meta"]["cached"] is True
        assert len(calls) == 1
        assert calls[0][0]["coordinates"] == [-99.1332, 19.4326]
        assert calls[0][2].isoformat() == "2002-01-01"
        # Native request limits are enforced before any upstream operation.
        huge = {**payload, "location": {"type": "bbox", "west": -180, "south": -90, "east": 180, "north": 90}}
        assert client.post("/api/v1/trend", json=huge).status_code == 422
        assert len(calls) == 1


def test_ee_regions_do_not_require_a_local_grid(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path))) as client:
        response = client.get("/api/v1/regions?provider=earth_engine")
        assert response.status_code == 200, response.text
        assert len(response.json()["states"]) == 32


def test_earth_engine_geometry_arguments_differ_for_points_and_polygons():
    from app.providers.earth_engine import geometry_options

    assert geometry_options({"type": "Point", "coordinates": [-99.1, 19.4]}) == {}
    assert geometry_options({"type": "Polygon", "coordinates": []}) == {"geodesic": False}
    assert geometry_options({"type": "MultiPolygon", "coordinates": []}) == {"geodesic": False}


@pytest.mark.parametrize("message", [
    "Too many concurrent aggregations.",
    "Quota exceeded for this project.",
    "User memory limit exceeded; rate limit hit",
])
def test_earth_engine_capacity_errors_are_reported_as_retryable(message):
    from app.providers.base import ProviderBusy, ProviderError
    from app.providers.earth_engine import translate_error

    assert isinstance(translate_error(RuntimeError(message)), ProviderBusy)
    other = translate_error(RuntimeError("Image.reduceRegion: invalid argument"))
    assert isinstance(other, ProviderError) and not isinstance(other, ProviderBusy)
