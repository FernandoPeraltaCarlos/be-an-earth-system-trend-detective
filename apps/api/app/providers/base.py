from dataclasses import dataclass
from datetime import date
from typing import Protocol

import pandas as pd


class ProviderError(RuntimeError):
    status_code = 502


class ProviderUnavailable(ProviderError):
    status_code = 503


class ProviderBusy(ProviderError):
    status_code = 429


class ProviderTimeout(ProviderError):
    status_code = 504


@dataclass
class MonthlyData:
    frame: pd.DataFrame
    source: str
    product: str
    provider: str
    spatial: dict
    start: date
    end: date
    warnings: list[str]
    original_units: str
    late_from: date | None = None
    daily: pd.Series | None = None      # Daily values (mm/day) when the provider is daily-based
    late: pd.Series | None = None       # Daily IMERG Late flags aligned with `daily`


class MonthlyProvider(Protocol):
    def query(self, location: dict, start: date, end: date) -> MonthlyData: ...
