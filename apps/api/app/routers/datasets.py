from typing import Literal
from fastapi import APIRouter, Request

from app.datasets.imerg import describe
from app.datasets.monthly import describe_monthly

router = APIRouter()


@router.get("/datasets/temperature")
def temperature_info(request: Request,
                     provider: Literal["local_temperature", "local_temperature_daily"] = "local_temperature") -> dict:
    return request.app.state.temperature_series.info(provider)


@router.get("/datasets/precipitation")
def precipitation_info(request: Request, provider: Literal["earth_engine", "local", "local_monthly"] = "local") -> dict:
    if provider == "earth_engine":
        return request.app.state.precipitation.providers[provider].info()
    if provider == "local_monthly":
        store = request.app.state.monthly
        with store.lock:
            return describe_monthly(store.open()[0])
    store = request.app.state.dataset
    with store.lock:
        ds = store.open()
        info = describe(ds)
        product = "GPM_3IMERGDF_07 + GPM_3IMERGDL_07" if info["preliminary_days"] else "GPM_3IMERGDF_07"
        return {**info, "provider": "local", "configured": True,
                "product": product, "units": "mm", "original_units": "mm/day", "coverage_verified": True}
