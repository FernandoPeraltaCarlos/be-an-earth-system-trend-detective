"""Bundled local monthly file vs a captured NASA Giovanni CSV for the same product, cell and year."""
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.giovanni import parse_csv

ROOT = Path(__file__).resolve().parents[1]


def test_local_monthly_matches_giovanni_capture_for_cdmx_2001():
    rows, _ = parse_csv((ROOT / "tests" / "fixtures" / "giovanni_imergm_2001.csv").read_text())
    stamps = pd.DatetimeIndex([row["date"] for row in rows])
    expected = [row["rate_mm_h"] * 24 * days for row, days in zip(rows, stamps.days_in_month)]
    with TestClient(create_app(Settings(_env_file=None, data_dir=ROOT / "data" / "imerg"))) as client:
        data = client.post("/api/v1/trend", json={
            "provider": "local_monthly", "location": {"type": "point", "latitude": 19.4326, "longitude": -99.1332},
            "start_date": "2001-01-01", "end_date": "2001-12-31"}).json()
    assert data["meta"]["location"]["latitude"] == pytest.approx(19.45, abs=1e-4)
    assert data["meta"]["location"]["longitude"] == pytest.approx(-99.15, abs=1e-4)
    local = [row["value"] for row in data["series"]]
    # The capture keeps three decimals in mm/h: up to 0.0005 mm/h × 744 h ≈ 0.37 mm of rounding per month.
    assert local == pytest.approx(expected, abs=0.4)
