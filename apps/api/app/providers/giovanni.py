"""Reference point queries only; never called by the public analysis endpoint."""

import csv
import io
from datetime import date

import httpx
from pydantic import SecretStr

from app.providers.base import MonthlyData, ProviderError, ProviderUnavailable
from app.providers.earth_engine import PRODUCT
from app.services.precipitation import monthly_from_rates


BASE_URL = "https://api.giovanni.earthdata.nasa.gov"
VARIABLE = "GPM_3IMERGM_07_precipitation"


def parse_csv(text: str) -> tuple[list[dict], dict]:
    rows = list(csv.reader(io.StringIO(text)))
    header = next((i for i, row in enumerate(rows) if row and row[0].strip().lower().split("(")[0].strip()
                   in {"time", "timestamp", "date", "datetime"}), None)
    if header is None:
        raise ProviderError("Giovanni CSV has no recognized time header. Real response compatibility must be verified.")
    metadata = {row[0].strip().lower(): row[1].strip() for row in rows[:header] if len(row) == 2}
    product = metadata.get("prod_name", "")
    parameter = metadata.get("param_short_name", "")
    if not product.startswith("GPM_3IMERGM") or not parameter.lower().endswith("precipitation"):
        raise ProviderError("Giovanni CSV does not identify the expected IMERG Monthly V07 precipitation variable.")
    units = metadata.get("unit", metadata.get("units", metadata.get("param_units", ""))).lower().replace(" ", "")
    if units not in {"mm/h", "mm/hr", "mm/hour"}:
        raise ProviderError("Giovanni units are not confirmed as mm/h; comparison stopped.")
    undefined = metadata.get("undef")
    observations = []
    try:
        for row in rows[header + 1:]:
            if not row or not any(part.strip() for part in row):
                continue
            raw = row[1].strip()
            value = None if raw.lower() in {"", "nan", "null", "n/a"} or raw == undefined else float(raw)
            if value is not None and (value < 0 or value == -9999.9):
                value = None
            observations.append({"date": row[0].strip(), "rate_mm_h": value})
    except (IndexError, ValueError) as error:
        raise ProviderError("Unrecognized Giovanni CSV data rows; no comparison was produced.") from error
    return observations, metadata


class GiovanniProvider:
    def __init__(self, token: SecretStr | None, client: httpx.Client | None = None):
        self.token = token
        self.client = client or httpx.Client(timeout=60, follow_redirects=False)
        self.last_metadata = {}

    def configured_variables(self) -> list[str]:
        try:
            response = self.client.get(f"{BASE_URL}/configured-variables")
            response.raise_for_status()
            values = response.json()["configured_variables"]
            if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                raise ValueError("Expected variable list.")
            return values
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise ProviderError("Could not confirm the Giovanni configured-variable catalogue.") from error

    def query(self, location: dict, start: date, end: date) -> MonthlyData:
        if location["type"] != "point":
            raise ValueError("This Giovanni reference client supports points only; regional averaging needs a separately verified service.")
        if self.token is None or not self.token.get_secret_value():
            raise ProviderUnavailable("EARTHDATA_TOKEN is missing; real Giovanni comparison is pending.")
        if VARIABLE not in self.configured_variables():
            raise ProviderUnavailable("IMERG Monthly V07 precipitation is not configured in Giovanni. No alternative product will be substituted.")
        try:
            response = self.client.get(
                f"{BASE_URL}/timeseries",
                params={"data": VARIABLE, "location": f"[{location['latitude']},{location['longitude']}]",
                        "time": f"{start.isoformat()}T00:00:00/{end.isoformat()}T23:59:59"},
                headers={"Authorization": f"Bearer {self.token.get_secret_value()}"},
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ProviderError("Giovanni point query failed. Verify token, permissions, coverage and quota; no validation is claimed.") from error
        rows, metadata = parse_csv(response.text)
        self.last_metadata = metadata
        return MonthlyData(
            monthly_from_rates(rows, start, end), f"NASA Giovanni {VARIABLE}", PRODUCT, "giovanni",
            {"location": location, "n_cells": None}, start, end,
            ["Point comparison only. Verify actual grid-cell alignment and CSV metadata before interpreting differences."],
            "mm/h",
        )

    def close(self):
        self.client.close()
