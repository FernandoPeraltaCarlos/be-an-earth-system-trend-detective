from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import mapping
from app.polygons import normalized_polygon


Latitude = Annotated[float, Field(ge=-90, le=90, strict=True, allow_inf_nan=False)]
Longitude = Annotated[float, Field(ge=-180, le=180, strict=True, allow_inf_nan=False)]


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["point"]
    latitude: Latitude
    longitude: Longitude


class BoundingBox(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["bbox"]
    west: Longitude
    south: Latitude
    east: Longitude
    north: Latitude

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Rectangle requires west < east and south < north.")
        return self


class RegionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["region"]
    code: str = Field(strict=True, pattern=r"^(?:[0-9]{2}|[0-9]{5})$")


class RegionDetails(RegionSelection):
    name: str
    level: Literal["pais", "estado", "municipio"]
    area_km2: float
    method: str


class PolygonSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["polygon"]
    geometry: dict
    name: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def valid_geometry(self) -> Self:
        self.geometry = mapping(normalized_polygon(self.geometry))
        return self


class TrendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["earth_engine", "local", "local_monthly", "local_temperature", "local_temperature_daily"] = "local"
    location: Annotated[Point | BoundingBox | RegionSelection | PolygonSelection, Field(discriminator="type")]
    start_date: date
    end_date: date
    frequency: Literal["daily", "weekly", "monthly", "annual"] = "monthly"
    remove_seasonality: bool = False

    @model_validator(mode="after")
    def validate_options(self) -> Self:
        if self.start_date > self.end_date:
            raise ValueError("Start date must not be after end date.")
        if self.frequency in ("daily", "weekly") and self.provider not in ("local", "local_temperature_daily"):
            raise ValueError("Daily and weekly views are only available with the local daily products.")
        if self.remove_seasonality and self.frequency != "monthly":
            raise ValueError("Seasonality removal requires monthly frequency.")
        return self


class SeriesValue(BaseModel):
    date: date
    value: float | None
    raw_value: float | None
    trend_value: float | None
    valid_days: int
    expected_days: int
    analysis_value: float | None
    final_days: int
    late_days: int
    quality: Literal["final", "preliminary", "mixed", "missing"]


class OLSResult(BaseModel):
    slope_per_decade: float
    confidence_interval_95: tuple[float, float]
    p_value: float
    r_squared: float
    significant: bool


class MKResult(BaseModel):
    tau: float
    p_value: float
    sen_slope_per_decade: float
    significant: bool


class TrendStatistics(BaseModel):
    ols: OLSResult
    mann_kendall: MKResult
    seasonal_mann_kendall: MKResult | None


class AnalysisMeta(BaseModel):
    provider: Literal["earth_engine", "local", "local_monthly", "local_temperature", "local_temperature_daily"]
    product: str
    original_units: str
    cached: bool
    coverage_basis: str
    source: str
    units: str
    frequency: Literal["daily", "weekly", "monthly", "annual"]
    remove_seasonality: bool
    start_date: date
    end_date: date
    n: int
    observed_days: int
    missing_days: int
    coverage: float
    n_cells: int | None
    location: Point | BoundingBox | RegionDetails | PolygonSelection
    area_km2: float | None = None
    area_basis: str | None = None
    late_from: date | None = None
    preliminary_days: int = 0
    displayed_periods: int
    alpha: float = 0.05


class DescriptiveStatistics(BaseModel):
    total_mm: float | None
    mean_mm: float | None
    max_mm: float | None
    max_date: date | None
    mean_c: float | None = None      # temperature series: means, never totals
    min_c: float | None = None
    max_c: float | None = None
    min_date: date | None = None
    complete_periods: int
    includes_preliminary: bool
    area_km2: float | None


class TrendResponse(BaseModel):
    series: list[SeriesValue]
    trend: TrendStatistics | None
    significant: bool | None
    meta: AnalysisMeta
    warnings: list[str]
    descriptive: DescriptiveStatistics
