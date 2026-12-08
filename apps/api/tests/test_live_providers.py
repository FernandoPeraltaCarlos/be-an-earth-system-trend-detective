"""Opt-in only. These tests consume real provider quota and need backend credentials."""

import os
from datetime import date

import pytest

from app.config import Settings
from app.providers.earth_engine import EarthEngineProvider
from app.providers.geometry import GeometryStore
from app.providers.giovanni import GiovanniProvider
from app.services.validation import compare_monthly


@pytest.mark.skipif(os.getenv("RUN_PROVIDER_COMPARISON") != "1", reason="Requires explicit opt-in, both credentials and real quota.")
def test_real_reference_point_comparison():
    settings = Settings()
    earth = EarthEngineProvider(settings, GeometryStore(settings.boundaries_dir, settings.ee_max_region_km2))
    reference = GiovanniProvider(settings.earthdata_token)
    try:
        point = {"type": "point", "latitude": 19.4326, "longitude": -99.1332}
        primary = earth.query(point, date(2001, 1, 1), date(2001, 12, 31))
        other = reference.query(point, primary.start, primary.end)
        report = compare_monthly(primary, other)
        assert report["paired_observations"] == 12
        assert report["product"] == "GPM_3IMERGM_07"
    finally:
        reference.close()
