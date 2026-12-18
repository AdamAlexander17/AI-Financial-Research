# 1. Test data: this fake user is only for tests
TEST_USER = {
    "organization_name": "Test Company",
    "full_name": "Test User",
    "email": "test@example.com",
    "password": "test12345",
}


# 2. Helper: register, log in, and return the token
def register_and_login(client):
    client.post("/auth/register", json=TEST_USER)
    response = client.post(
        "/auth/login",
        json={"email": TEST_USER["email"], "password": TEST_USER["password"]},
    )
    return response.json()["access_token"]


# 3. Health route
def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# 4. Register
def test_register_success(client):
    response = client.post("/auth/register", json=TEST_USER)
    body = response.json()
    assert response.status_code == 201
    assert body["email"] == "test@example.com"
    assert body["role"] == "admin"
    assert "password" not in body
    assert "hashed_password" not in body


def test_register_duplicate_email(client):
    client.post("/auth/register", json=TEST_USER)
    response = client.post("/auth/register", json=TEST_USER)
    assert response.status_code == 409


def test_register_short_password(client):
    data = {**TEST_USER, "password": "123"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 422


# 5. Login
def test_login_success(client):
    token = register_and_login(client)
    assert len(token) > 20


def test_login_wrong_password(client):
    client.post("/auth/register", json=TEST_USER)
    response = client.post(
        "/auth/login",
        json={"email": TEST_USER["email"], "password": "wrong-password"},
    )
    assert response.status_code == 401


def test_login_unknown_email(client):
    response = client.post(
        "/auth/login",
        json={"email": "nobody@example.com", "password": "test12345"},
    )
    assert response.status_code == 401


# 6. Protected route /auth/me
def test_me_without_token(client):
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_me_with_invalid_token(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer invalid-token"})
    assert response.status_code == 401


def test_me_with_valid_token(client):
    token = register_and_login(client)
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["email"] == "test@example.com"