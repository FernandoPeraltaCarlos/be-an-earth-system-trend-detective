from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from app.providers.base import ProviderError, ProviderUnavailable
from app.providers.giovanni import GiovanniProvider, VARIABLE, parse_csv
from app.services.validation import compare_monthly


CSV = "prod_name,GPM_3IMERGM.07\nparam_short_name,/Grid/precipitation\nunit,mm/hr\nundef,-9999.9\n,\nTimestamp (UTC),Data\n2000-01-01 00:00,1\n2000-02-01 00:00,2\n"


def test_official_point_contract_and_normalization_without_real_credentials():
    requests = []
    def respond(request):
        requests.append(request)
        if request.url.path.endswith("configured-variables"):
            assert "authorization" not in request.headers
            return httpx.Response(200, json={"configured_variables": [VARIABLE]})
        assert request.url.params["data"] == VARIABLE
        assert request.url.params["location"] == "[19.4,-99.1]"
        assert request.headers["authorization"] == "Bearer test-placeholder"
        return httpx.Response(200, text=CSV)
    provider = GiovanniProvider(SecretStr("test-placeholder"), httpx.Client(transport=httpx.MockTransport(respond)))
    try:
        result = provider.query({"type": "point", "latitude": 19.4, "longitude": -99.1},
                                date(2000, 1, 1), date(2000, 2, 29))
        assert result.frame.value.tolist() == [744, 1392]
        assert len(requests) == 2
        comparison = compare_monthly(result, result)
        assert comparison["maximum_absolute_difference_mm"] == 0
        assert comparison["paired_observations"] == 2
    finally:
        provider.close()


@pytest.mark.parametrize("text", [CSV.replace("mm/hr", "mm/day"), CSV.replace("GPM_3IMERGM.07", "OTHER_PRODUCT"), "invalid response"])
def test_unknown_units_or_product_never_produce_a_comparison(text):
    with pytest.raises(ProviderError):
        parse_csv(text)


def test_token_and_catalogue_compatibility_are_required():
    provider = GiovanniProvider(None)
    try:
        with pytest.raises(ProviderUnavailable):
            provider.query({"type": "point", "latitude": 0, "longitude": 0}, date(2000, 1, 1), date(2000, 2, 29))
    finally:
        provider.close()
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"configured_variables": []})))
    provider = GiovanniProvider(SecretStr("test-placeholder"), client)
    try:
        with pytest.raises(ProviderUnavailable):
            provider.query({"type": "point", "latitude": 0, "longitude": 0}, date(2000, 1, 1), date(2000, 2, 29))
    finally:
        provider.close()


def test_real_captured_csv_metadata_and_values():
    from pathlib import Path

    text = (Path(__file__).parent / "fixtures" / "giovanni_imergm_2001.csv").read_text()
    rows, metadata = parse_csv(text)
    assert len(rows) == 12
    assert metadata["prod_name"] == "GPM_3IMERGM.07"
    assert rows[0] == {"date": "2001-01-01 00:00", "rate_mm_h": 0.009}
    assert rows[-1]["rate_mm_h"] == 0.012


def test_real_csv_undefined_value_becomes_missing():
    from pathlib import Path

    text = (Path(__file__).parent / "fixtures" / "giovanni_imergm_2001.csv").read_text()
    rows, _ = parse_csv(text.replace("2001-03-01 00:00,0.025", "2001-03-01 00:00,-9999.9"))
    assert rows[2]["rate_mm_h"] is None
