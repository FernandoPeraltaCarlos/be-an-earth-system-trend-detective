import logging
from datetime import date
from threading import Lock

from app.config import Settings
from app.providers.base import MonthlyData, ProviderBusy, ProviderError, ProviderTimeout, ProviderUnavailable
from app.providers.geometry import GeometryStore
from app.services.precipitation import monthly_from_rates
from app.polygons import polygon_area_km2
from shapely.geometry import shape


COLLECTION = "NASA/GPM_L3/IMERG_MONTHLY_V07"
PRODUCT = "GPM_3IMERGM_07"
START, END = date(1998, 1, 1), date(2024, 12, 31)
logger = logging.getLogger("uvicorn.error")


def geometry_options(geometry: dict) -> dict:
    # ee.Geometry.Point rejects 'geodesic'; polygons need planar edges to match the grid.
    return {} if geometry["type"] == "Point" else {"geodesic": False}


CAPACITY_MARKERS = ("too many concurrent", "quota", "rate limit", "limit exceeded", "too many requests")


def translate_error(error: Exception) -> ProviderError:
    message = str(error).lower()
    status = getattr(getattr(error, "resp", None), "status", None)
    if status == 429 or any(marker in message for marker in CAPACITY_MARKERS):
        return ProviderBusy("Earth Engine is at capacity or over quota. Retry shortly, or explicitly select the local backup.")
    return ProviderError("Earth Engine request failed. Check server credentials, project permissions and the server log.")


class EarthEngineTransport:
    """The only operational network boundary; initialized lazily, never interactively."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = Lock()
        self.initialized = False

    def fetch(self, geometry: dict, start: date, end_exclusive: date, point: bool) -> list[dict]:
        import ee
        import httplib2
        from google.oauth2 import service_account

        try:
            with self.lock:
                if not self.initialized:
                    ee.data.setMaxRetries(0)
                    credentials = service_account.Credentials.from_service_account_file(
                        str(self.settings.ee_credentials_file), scopes=ee.oauth.SCOPES,
                    )
                    ee.Initialize(credentials=credentials, project=self.settings.ee_project_id,
                                  http_transport=httplib2.Http(timeout=self.settings.ee_timeout_seconds))
                    ee.data.setDeadline(self.settings.ee_timeout_seconds * 1000)
                    self.initialized = True
            region = ee.Geometry(geometry, **geometry_options(geometry))
            images = ee.ImageCollection(COLLECTION).filterDate(start.isoformat(), end_exclusive.isoformat()).filterBounds(region).select("precipitation")

            def summarize(raw_image):
                image = ee.Image(raw_image)
                band = image.select("precipitation")
                # No crs/scale: reduceRegion then uses the band's native 0.1 degree grid.
                options = dict(geometry=region, maxPixels=10_000_000, bestEffort=False, tileScale=4)
                if point:
                    value = band.reduceRegion(reducer=ee.Reducer.first(), **options).get("precipitation")
                else:
                    area = ee.Image.pixelArea().updateMask(band.mask()).rename("area")
                    reduced = band.multiply(area).rename("weighted").addBands(area).reduceRegion(reducer=ee.Reducer.sum(), **options)
                    value = ee.Algorithms.If(reduced.get("area"),
                        ee.Number(reduced.get("weighted")).divide(ee.Number(reduced.get("area"))), None)
                return ee.Feature(None, {"date": ee.Date(image.get("system:time_start")).format("YYYY-MM-dd"),
                                         "rate_mm_h": value})

            # One evaluation of a server-side graph, not one getInfo per month.
            response = ee.FeatureCollection(images.toList(images.size()).map(summarize)).getInfo()
            return [feature["properties"] for feature in response["features"]]
        except (TimeoutError, OSError) as error:
            logger.error("Earth Engine transport error: %s: %s", type(error).__name__, str(error)[:500])
            raise ProviderTimeout("Earth Engine request timed out or could not connect. Retry later.") from error
        except Exception as error:
            logger.error("Earth Engine request failed: %s.%s: %s", type(error).__module__, type(error).__name__, str(error)[:500])
            raise translate_error(error) from error


class EarthEngineProvider:
    def __init__(self, settings: Settings, geometries: GeometryStore):
        self.settings, self.geometries = settings, geometries
        self.transport = EarthEngineTransport(settings)

    @property
    def configured(self):
        return bool(self.settings.ee_project_id and self.settings.ee_credentials_file
                    and self.settings.ee_credentials_file.is_file())

    def info(self):
        return {
            "id": "precipitation", "name": "Monthly precipitation", "provider": "earth_engine",
            "product": PRODUCT, "source": COLLECTION, "units": "mm", "original_units": "mm/h",
            "definition": "Monthly NASA IMERG precipitation rate converted to monthly accumulated depth. One millimeter equals one liter per square meter.",
            "start_date": START.isoformat(), "end_date": END.isoformat(), "available_days": None,
            "available_periods": [{"start_date": START.isoformat(), "end_date": END.isoformat()}],
            "bbox": {"west": -180, "south": -90, "east": 180, "north": 90},
            "resolution_deg": 0.1, "seasonality_available": True,
            "configured": self.configured, "coverage_verified": False,
            "notes": "Configured window 1998–2024. The collection currently lists 333 monthly images (1998-01 to 2025-09); each query reports the months actually returned.",
        }

    def query(self, location: dict, start: date, end: date) -> MonthlyData:
        if not self.configured:
            raise ProviderUnavailable("Earth Engine is not configured. Set EE_PROJECT_ID and mount EE_CREDENTIALS_FILE, or explicitly select the local backup.")
        first, last = max(start, START), min(end, END)
        if first > last:
            raise ValueError("No dates overlap the configured Earth Engine window (1998–2024).")
        geometry, selected = self.geometries.resolve(location)
        import pandas as pd

        begin = first.replace(day=1)
        stop = (pd.Timestamp(last).replace(day=1) + pd.offsets.MonthBegin(1)).date()
        rows = self.transport.fetch(geometry, begin, stop, location["type"] == "point")
        frame = monthly_from_rates(rows, first, last)
        if not frame.value.notna().any():
            raise ValueError("No complete valid monthly observations for the selected location and dates.")
        warnings = ["No Giovanni comparison is run for individual queries; reference comparisons and their status are recorded in docs/validation.md."]
        if first != start or last != end:
            warnings.append("Dates were clipped to the configured Earth Engine window.")
        if location["type"] == "region":
            warnings.append("Earth Engine uses simplified INEGI polygons; these differ from the finer geometries used in local precomputed series.")
        spatial = {"location": selected, "n_cells": None}
        if location["type"] in ("bbox", "polygon"):
            spatial.update(area_km2=polygon_area_km2(shape(geometry)),
                           area_basis="Geodesic area of requested geometry (WGS84); not observed grid-cell coverage")
        return MonthlyData(frame, COLLECTION, PRODUCT, "earth_engine",
                           spatial, first, last, warnings, "mm/h")
