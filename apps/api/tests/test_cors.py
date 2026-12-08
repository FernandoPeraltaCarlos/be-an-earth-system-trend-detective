def test_local_origin_can_preflight_post(client):
    response = client.options(
        "/api/v1/trend",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_unknown_origin_is_not_allowed(client):
    response = client.get(
        "/api/v1/health", headers={"Origin": "https://unrelated.example"}
    )
    assert "access-control-allow-origin" not in response.headers
