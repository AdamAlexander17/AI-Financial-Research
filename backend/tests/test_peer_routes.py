# Tests for the peer routes. Sample data only: Yahoo is replaced by fakes, no network.
from decimal import Decimal

from tests.test_chat import login_as
from tests.test_companies import fake_market
from tests.test_peer_service import fake_peers


# 1. No peers without login
def test_peers_requires_login(client, fake_market, fake_peers):
    response = client.get("/companies/SAMPLE/peers")
    assert response.status_code == 401
    assert fake_peers["calls"] == 0


# 2. The automatic comparison
def test_peers(client, fake_market, fake_peers):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/sample/peers", headers=headers)
    assert response.status_code == 200

    body = response.json()
    assert body["chosen_by"] == "auto"
    assert body["method"] == "same industry, similar size"
    assert body["company"]["ticker"] == "SAMPLE"
    assert len(body["peers"]) == 3
    assert Decimal(body["median"]["pe"]) == Decimal("10.4")
    assert body["median"]["ebitda_margin_pct"] is None


# 3. A user sets their own list, then goes back to the automatic one
def test_user_sets_own_peers(client, fake_market, fake_peers):
    headers = login_as(client, "a@example.com")

    response = client.put(
        "/companies/SAMPLE/peers", json={"tickers": ["peera", "PEERB", "PEERA"]}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["chosen_by"] == "user"
    assert body["method"] == "chosen by the user"
    assert [peer["ticker"] for peer in body["peers"]] == ["PEERA", "PEERB"]
    assert fake_peers["calls"] == 0

    response = client.delete("/companies/SAMPLE/peers", headers=headers)
    assert response.status_code == 204

    body = client.get("/companies/SAMPLE/peers", headers=headers).json()
    assert body["chosen_by"] == "auto"
    assert len(body["peers"]) == 3


# 4. The list of one organization is not shown to another organization
def test_own_peers_are_private(client, fake_market, fake_peers):
    first = login_as(client, "a@example.com")
    second = login_as(client, "b@example.com")
    client.put("/companies/SAMPLE/peers", json={"tickers": ["PEERA"]}, headers=first)

    body = client.get("/companies/SAMPLE/peers", headers=second).json()

    assert body["chosen_by"] == "auto"
    assert len(body["peers"]) == 3


# 5. Wrong lists are refused
def test_wrong_peer_lists(client, fake_market, fake_peers):
    headers = login_as(client, "a@example.com")

    response = client.put("/companies/SAMPLE/peers", json={"tickers": ["NOPE"]}, headers=headers)
    assert response.status_code == 400

    response = client.put("/companies/SAMPLE/peers", json={"tickers": ["sample"]}, headers=headers)
    assert response.status_code == 400

    response = client.put("/companies/SAMPLE/peers", json={"tickers": []}, headers=headers)
    assert response.status_code == 422

    # nothing was saved: the list is still the automatic one
    body = client.get("/companies/SAMPLE/peers", headers=headers).json()
    assert body["chosen_by"] == "auto"