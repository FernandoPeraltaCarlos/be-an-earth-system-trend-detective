import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(_env_file=None, cors_origins="http://localhost:3000", cors_origin_regex="")
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client
