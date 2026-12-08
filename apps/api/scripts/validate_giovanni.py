"""Run inside the API project/container; no Earthaccess dependency or interactive login."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.providers.base import ProviderError, ProviderUnavailable
from app.providers.earth_engine import EarthEngineProvider
from app.providers.geometry import GeometryStore
from app.providers.giovanni import GiovanniProvider, VARIABLE
from app.schemas.trend import TrendRequest
from app.services.validation import compare_monthly


def main() -> int:
    parser = argparse.ArgumentParser(description="Reproducible point contrast: Earth Engine vs Giovanni.")
    parser.add_argument("--list-variables", action="store_true", help="Public catalogue only; no credentials required.")
    parser.add_argument("--latitude", type=float)
    parser.add_argument("--longitude", type=float)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--output", type=Path, help="Optional JSON report; never contains tokens.")
    args = parser.parse_args()
    settings = Settings()
    client = GiovanniProvider(settings.earthdata_token)
    try:
        if args.list_variables:
            values = client.configured_variables()
            print(json.dumps({"expected_variable": VARIABLE, "configured": VARIABLE in values,
                              "imerg_variables": [value for value in values if "IMERG" in value]}, indent=2))
            return 0
        request = TrendRequest(
            provider="earth_engine",
            location={"type": "point", "latitude": args.latitude, "longitude": args.longitude},
            start_date=args.start_date, end_date=args.end_date,
        )
        if settings.earthdata_token is None or not settings.earthdata_token.get_secret_value():
            raise ProviderUnavailable("EARTHDATA_TOKEN is missing; no Earth Engine query or comparison was attempted.")
        earth = EarthEngineProvider(settings, GeometryStore(settings.boundaries_dir, settings.ee_max_region_km2))
        primary = earth.query(request.location.model_dump(), request.start_date, request.end_date)
        reference = client.query(request.location.model_dump(), primary.start, primary.end)
        report = compare_monthly(primary, reference)
        report["query"] = request.model_dump(mode="json")
        report["earth_engine_source"] = primary.source
        report["giovanni_source"] = reference.source
        report["warnings"] = primary.warnings + reference.warnings
        text = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            args.output.write_text(text + "\n")
        print(text)
        return 0
    except (ProviderError, ValueError) as error:
        print(json.dumps({"status": "not_validated", "error": str(error)}), file=sys.stderr)
        return 2
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
