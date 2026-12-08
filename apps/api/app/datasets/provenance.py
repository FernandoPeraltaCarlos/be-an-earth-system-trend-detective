"""Bind a regional artifact to an explicitly attested set of source grids."""
import hashlib
import json


def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def make_manifest(directory):
    grids = sorted(directory.glob("imerg_mexico_daily_*.nc"))
    if not grids:
        raise ValueError("No daily grid files found.")
    return {
        "version": 1,
        "grid_files": {path.name: sha256_file(path) for path in grids},
        "zonal_sha256": sha256_file(directory / "zonal_series.nc"),
    }


def validate_manifest(directory, path):
    try:
        expected = json.loads(path.read_text())
        actual = make_manifest(directory)
        if expected != actual:
            raise ValueError("Grid/zonal hashes differ from the co-generation manifest.")
    except (OSError, ValueError, TypeError) as error:
        raise ValueError("Regional provenance is missing or stale. Publish a verified grid/zonal manifest together.") from error
