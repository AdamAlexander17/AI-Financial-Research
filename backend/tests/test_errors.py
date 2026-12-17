# 1. Imports
from app.main import app


# 2. Jaan-boojhkar tootne wala route, sirf is test ke liye
@app.get("/test-error")
def broken_route():
    raise RuntimeError("secret detail")


# 3. Har response par request id honi chahiye
def test_request_id_header(client):
    response = client.get("/health")
    assert "X-Request-ID" in response.headers


# 4. Unhandled error: saaf 500, andar ki detail bahar nahi
def test_unhandled_error_returns_500(client):
    response = client.get("/test-error")
    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "secret detail" not in response.text
    assert "X-Request-ID" in response.headers