import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings
from app.datasets.imerg import DatasetUnavailable, ImergDataset
from app.datasets.monthly import TEMPERATURE_DAILY, TEMPERATURE_MONTHLY, MonthlyDataset
from app.datasets.zonal import ZonalDataset
from app.measures.service import MeasureService
from app.providers.base import ProviderError
from app.providers.geometry import GeometryStore
from app.services.temperature import TemperatureSeriesService
from app.services.timeseries import PrecipitationService
from app.routers import boundaries, datasets, health, maps, measures, regions, trend

logger = logging.getLogger("uvicorn.error")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(
            "CORS origins: %s; preview regex: %s",
            settings.allowed_origins,
            settings.cors_origin_regex or "(disabled)",
        )
        try:
            yield
        finally:
            app.state.monthly.close()
            app.state.temperature_monthly.close()
            app.state.temperature_daily.close()
            app.state.zonal.close()
            app.state.dataset.close()

    application = FastAPI(title="Earth Trend API", version="0.4.0", lifespan=lifespan)
    application.state.dataset = ImergDataset(settings.data_dir)
    application.state.zonal = ZonalDataset(settings.data_dir, application.state.dataset, settings.zonal_manifest_file)
    application.state.monthly = MonthlyDataset(settings.data_dir, application.state.dataset.lock)
    lock = application.state.dataset.lock  # every NetCDF reader shares one lock order
    application.state.temperature_monthly = MonthlyDataset(settings.temperature_dir, lock, TEMPERATURE_MONTHLY)
    application.state.temperature_daily = MonthlyDataset(settings.temperature_dir, lock, TEMPERATURE_DAILY)
    application.state.geometries = GeometryStore(settings.boundaries_dir, settings.ee_max_region_km2)
    application.state.precipitation = PrecipitationService(
        settings, application.state.dataset, application.state.zonal, application.state.geometries,
        application.state.monthly,
    )
    application.state.temperature_series = TemperatureSeriesService(
        application.state.temperature_monthly, application.state.temperature_daily, settings.ee_max_region_km2)
    application.state.measures = MeasureService(
        application.state.dataset, application.state.zonal, application.state.monthly, settings.ee_max_region_km2,
        application.state.temperature_monthly, application.state.temperature_daily, application.state.geometries,
    )
    application.add_middleware(GZipMiddleware, minimum_size=1024)

    @application.exception_handler(ProviderError)
    async def provider_error(request: Request, error: ProviderError):
        headers = {"Retry-After": "5"} if error.status_code == 429 else None
        return JSONResponse(status_code=error.status_code, content={"detail": str(error)}, headers=headers)

    @application.exception_handler(DatasetUnavailable)
    async def dataset_error(request: Request, error: DatasetUnavailable):
        logger.error("Precipitation dataset unavailable: %s", error)
        return JSONResponse(status_code=503, content={"detail": str(error)})

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        # Raw inputs may contain non-finite numbers that JSON cannot serialize.
        return JSONResponse(
            status_code=422,
            content={"detail": jsonable_encoder(error.errors(), exclude={"input"})},
        )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
    )
    application.include_router(health.router, prefix="/api/v1")
    application.include_router(datasets.router, prefix="/api/v1")
    application.include_router(regions.router, prefix="/api/v1")
    application.include_router(boundaries.router, prefix="/api/v1")
    application.include_router(trend.router, prefix="/api/v1")
    application.include_router(maps.router, prefix="/api/v1")
    application.include_router(measures.router, prefix="/api/v1")
    return application


app = create_app()
