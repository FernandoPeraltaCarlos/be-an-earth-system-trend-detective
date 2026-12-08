from typing import Literal
from fastapi import APIRouter, Request

from app.datasets.zonal import catalog
from app.providers.geometry import SOURCE

router = APIRouter()


@router.get("/regions")
def regions(request: Request, provider: Literal["earth_engine", "local", "local_monthly", "local_temperature",
                                                "local_temperature_daily"] = "local") -> dict:
    if provider.startswith("local_temperature"):  # same INEGI regions as the IMERG files
        provider = "local_monthly"
    if provider == "earth_engine":
        return request.app.state.geometries.catalog()
    if provider == "local_monthly":
        store = request.app.state.monthly
        with store.lock:
            zonal = store.open()[1]
            # The monthly regional file declares its method but not its boundary source.
            return catalog(zonal if "boundaries" in zonal.attrs else zonal.assign_attrs(boundaries=SOURCE))
    store = request.app.state.zonal
    with store.lock:
        return catalog(store.open())
