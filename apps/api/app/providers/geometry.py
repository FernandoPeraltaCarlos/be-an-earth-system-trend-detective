import json
import math
from pathlib import Path
from threading import RLock

from pyproj import Geod
from shapely import orient_polygons
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from app.providers.base import ProviderUnavailable
from app.polygons import normalized_polygon, enforce_polygon_limit


SOURCE = "INEGI, Marco Geoestadístico, Encuesta Intercensal 2025 (ed. 2026)"


class GeometryStore:
    def __init__(self, directory: Path, max_area_km2: float):
        self.directory, self.max_area = directory, max_area_km2
        self.lock = RLock()
        self.regions = None

    def _load(self):
        with self.lock:
            if self.regions is not None:
                return
            try:
                states = json.loads((self.directory / "estados.geojson").read_text())["features"]
                records = {}
                polygons = []
                for feature in states:
                    props = feature["properties"]
                    code = props["CVE_ENT"]
                    records[code] = self._record(code, props["NOMGEO"], "estado", feature["geometry"])
                    polygons.append(shape(feature["geometry"]))
                    for municipality in json.loads((self.directory / "municipios" / f"{code}.geojson").read_text())["features"]:
                        p = municipality["properties"]
                        records[p["CVEGEO"]] = self._record(p["CVEGEO"], p["NOMGEO"], "municipio", municipality["geometry"])
                records["00"] = self._record("00", "México", "pais", mapping(unary_union(polygons)))
                self.regions = records
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise ProviderUnavailable("INEGI geometry files are unavailable or invalid.") from error

    @staticmethod
    def _record(code, name, level, geometry):
        polygon = shape(geometry)
        if polygon.is_empty or not polygon.is_valid or polygon.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError("Invalid INEGI polygon.")
        area = abs(Geod(ellps="WGS84").geometry_area_perimeter(orient_polygons(polygon))[0]) / 1e6
        return {"code": code, "name": name, "level": level, "area_km2": area, "geometry": mapping(polygon)}

    def catalog(self):
        self._load()
        def public(record):
            return {k: v for k, v in record.items() if k != "geometry"}
        states = []
        for record in sorted(self.regions.values(), key=lambda row: row["name"].casefold()):
            if record["level"] == "estado":
                municipalities = [public(row) for row in self.regions.values()
                                  if row["level"] == "municipio" and row["code"].startswith(record["code"])]
                states.append({**public(record), "municipalities": sorted(municipalities, key=lambda row: row["name"].casefold())})
        return {"country": public(self.regions["00"]), "states": states, "source": SOURCE,
                "method": "Simplified INEGI polygons; Earth Engine native-grid pixel-area weighting"}

    def resolve(self, location: dict):
        if location["type"] == "point":
            return {"type": "Point", "coordinates": [location["longitude"], location["latitude"]]}, location
        if location["type"] == "polygon":
            polygon = normalized_polygon(location["geometry"])
            enforce_polygon_limit(polygon, self.max_area)
            return mapping(polygon), location
        if location["type"] == "bbox":
            w, s, e, n = [location[key] for key in ("west", "south", "east", "north")]
            area = 6371.0088**2 * math.radians(e - w) * (math.sin(math.radians(n)) - math.sin(math.radians(s)))
            geometry = {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
            selected = location
        else:
            self._load()
            if location["code"] not in self.regions:
                raise ValueError("Unknown INEGI region code.")
            record = self.regions[location["code"]]
            geometry, area = record["geometry"], record["area_km2"]
            selected = {"type": "region", **{k: v for k, v in record.items() if k != "geometry"},
                        "method": "Earth Engine pixel-area weighted mean over simplified INEGI geometry"}
        if area > self.max_area:
            raise ValueError("Selected region exceeds EE_MAX_REGION_KM2.")
        return geometry, selected
