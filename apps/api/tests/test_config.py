from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_origin_list_is_normalized():
    settings = Settings(
        _env_file=None,
        cors_origins=" http://localhost:3000/ , https://app.example/ , ",
    )
    assert settings.allowed_origins == ["http://localhost:3000", "https://app.example"]


def test_environment_configures_cors(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://web.example")
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"^https://earth-trend-[a-z0-9-]+-team\.vercel\.app$")
    settings = Settings(_env_file=None)
    assert settings.allowed_origins == ["https://web.example"]
    assert settings.cors_origin_regex
    with TestClient(create_app(settings)) as client:
        for origin, allowed in [
            ("https://web.example", True),
            ("https://earth-trend-git-feature-team.vercel.app", True),
            ("https://other-project.vercel.app", False),
            ("https://earth-trend-git-feature-team.vercel.app.attacker.example", False),
        ]:
            response = client.options(
                "/api/v1/trend",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert response.status_code == (200 if allowed else 400)
            assert response.headers.get("access-control-allow-origin") == (origin if allowed else None)
