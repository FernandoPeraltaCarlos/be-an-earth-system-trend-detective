from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.measures.catalog import BASELINE, CATALOG
from app.schemas.trend import BoundingBox, Point, PolygonSelection, RegionSelection

Place = Annotated[Point | BoundingBox | RegionSelection | PolygonSelection, Field(discriminator="type")]
Year = Annotated[int, Field(ge=1990, le=2100)]
YearRange = tuple[Year, Year]
MeasureId = Literal[tuple(CATALOG)]  # type: ignore[valid-type]


class MeasureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    measure: MeasureId
    place: Place
    place2: Place | None = None
    months: list[Annotated[int, Field(ge=1, le=12)]] = Field(default_factory=lambda: list(range(1, 13)), min_length=1, max_length=12)
    season: Literal["rainy", "dry"] | None = None
    period: YearRange | None = None
    baseline: YearRange = BASELINE
    threshold: float = Field(default=1.0, gt=0, le=500)
    days: int = Field(default=7, ge=2, le=60)
    scale: Literal[1, 3, 6, 12] = 3
    percentile: float = Field(default=90.0, ge=50, le=99.5)            # hot day / warm night threshold
    temp_threshold: float | None = Field(default=None, ge=-40, le=60)  # fixed °C threshold instead of a percentile
    min_run: int = Field(default=3, ge=2, le=15)                       # consecutive hot days for a heat wave
    a: YearRange | None = None
    b: YearRange | None = None

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        if len(set(self.months)) != len(self.months):
            raise ValueError("Months must not repeat.")
        for name in ("period", "baseline", "a", "b"):
            value = getattr(self, name)
            if value is not None and value[0] > value[1]:
                raise ValueError(f"{name} must be [start_year, end_year].")
        return self


class PanelSide(BaseModel):
    """One A | B panel as the insights see it: its variable, place, months and years."""
    model_config = ConfigDict(extra="forbid")
    variable: Literal["precipitation", "temperature"]
    place: Place
    months: list[Annotated[int, Field(ge=1, le=12)]] = Field(default_factory=lambda: list(range(1, 13)), min_length=1, max_length=12)
    season: Literal["rainy", "dry"] | None = None
    period: YearRange | None = None


class ClimographRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    place: Place
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start > self.end:
            raise ValueError("Start date must not be after end date.")
        return self


class InsightRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a: PanelSide
    b: PanelSide
    # "a": both variables on Panel A's place, months and years (default guardrail); "own": each panel's place,
    # over the months and years both share (e.g. rain in the Sierra vs heat on the coast).
    align: Literal["a", "own"] = "a"
    percentile: float = Field(default=90.0, ge=50, le=99.5)
    days: int = Field(default=7, ge=2, le=60)
    scale: Literal[1, 3, 6, 12] = 3
