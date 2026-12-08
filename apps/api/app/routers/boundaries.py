from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import FileResponse

router = APIRouter()


def boundary_file(path):
    if not path.is_file():
        raise HTTPException(404, "Boundary file not found.")
    return FileResponse(path, media_type="application/geo+json", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/boundaries/states")
def states(request: Request):
    return boundary_file(request.app.state.geometries.directory / "estados.geojson")


@router.get("/boundaries/municipalities/{code}")
def municipalities(request: Request, code: str = Path(pattern=r"^[0-9]{2}$")):
    return boundary_file(request.app.state.geometries.directory / "municipios" / f"{code}.geojson")
