import numpy as np
from pyproj import Geod
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from shapely.errors import ShapelyError


def normalized_polygon(geojson: dict):
    try:
        if geojson.get("type") == "Feature":
            geojson = geojson["geometry"]
        elif geojson.get("type") == "FeatureCollection":
            geojson = mapping(unary_union([shape(feature["geometry"]) for feature in geojson["features"]]))
        polygon = shape(geojson)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, ShapelyError) as error:
        raise ValueError("Invalid polygon GeoJSON.") from error
    if polygon.geom_type not in ("Polygon", "MultiPolygon") or polygon.is_empty or not polygon.is_valid or polygon.has_z:
        raise ValueError("Use a valid, nonempty 2D Polygon or MultiPolygon.")
    w, s, e, n = polygon.bounds
    if not np.isfinite(polygon.bounds).all() or w < -180 or e > 180 or s < -90 or n > 90 or e - w > 180:
        raise ValueError("Polygon coordinates must be valid lon/lat without crossing the antimeridian.")
    parts = list(polygon.geoms) if polygon.geom_type == "MultiPolygon" else [polygon]
    count = sum(len(part.exterior.coords) + sum(len(ring.coords) for ring in part.interiors) for part in parts)
    if count > 10_000:
        raise ValueError("Polygon exceeds 10000 vertices.")
    return polygon


def polygon_area_km2(polygon) -> float:
    from shapely import orient_polygons
    return abs(Geod(ellps="WGS84").geometry_area_perimeter(orient_polygons(polygon))[0]) / 1e6


def enforce_polygon_limit(polygon, maximum):
    if polygon_area_km2(polygon) > maximum:
        raise ValueError("Polygon exceeds the configured maximum area.")
