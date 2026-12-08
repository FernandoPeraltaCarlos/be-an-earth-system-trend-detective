from fastapi import APIRouter, HTTPException, Request

from app.schemas.trend import TrendRequest, TrendResponse

router = APIRouter()


@router.post("/trend", response_model=TrendResponse)
def trend(parameters: TrendRequest, request: Request) -> dict:
    try:
        if parameters.provider.startswith("local_temperature"):
            return request.app.state.temperature_series.run(parameters)
        return request.app.state.precipitation.run(parameters)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
