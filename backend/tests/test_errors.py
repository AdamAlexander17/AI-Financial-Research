# 1. Imports
from app.main import app


# 2. A route that fails on purpose, only for this test
@app.get("/test-error")
def broken_route():
    raise RuntimeError("secret detail")


# 3. Every response must carry a request ID
def test_request_id_header(client):
    response = client.get("/health")
    assert "X-Request-ID" in response.headers


# 4. Unhandled error: a clean 500, with no internal detail leaked
def test_unhandled_error_returns_500(client):
    response = client.get("/test-error")
    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "secret detail" not in response.text
    assert "X-Request-ID" in response.headers