from fastapi import APIRouter, HTTPException, Request

from app.schemas.measures import ClimographRequest, InsightRequest, MeasureRequest

router = APIRouter()


@router.get("/measures")
def list_measures(request: Request) -> list[dict]:
    """Catalog of self-guided measures with their availability for the bundled data."""
    return request.app.state.measures.catalog()


@router.post("/measure")
def run_measure(parameters: MeasureRequest, request: Request) -> dict:
    try:
        return request.app.state.measures.compute(parameters)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("/insights")
def run_insights(parameters: InsightRequest, request: Request) -> dict:
    """Temperature × precipitation links between panels A and B, shown only when relevant and significant."""
    try:
        return request.app.state.measures.insights(parameters)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("/climograph")
def run_climograph(parameters: ClimographRequest, request: Request) -> dict:
    """Mean monthly rain and temperature for a place and window (joint A | B view)."""
    try:
        return request.app.state.measures.climograph(parameters.place.model_dump(), parameters.start, parameters.end)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
