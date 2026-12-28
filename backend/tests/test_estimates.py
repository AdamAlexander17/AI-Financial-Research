# Tests for the estimates route and the grid. Sample data only: no network.
from datetime import date
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import FinancialValue
from app.services import valuation_service
from app.services.estimate_service import Scenario
from app.services.valuation_service import Multiple
from tests.test_chat import login_as
from tests.test_companies import fake_market
from tests.test_peer_service import fake_peers

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)


# 1. FAKE statements with three years (tests only), so there is enough history.
#    Revenue grows 10% every year; the net margin is 5%, 10%, 10%.
@pytest.fixture
def fake_history(monkeypatch, fake_market):
    def fake_values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1210")),
            FinancialValue("income", "net_income", FY26, Decimal("121")),
            FinancialValue("income", "eps_basic", FY26, Decimal("5")),
            FinancialValue("income", "revenue", FY25, Decimal("1100")),
            FinancialValue("income", "net_income", FY25, Decimal("110")),
            FinancialValue("income", "revenue", FY24, Decimal("1000")),
            FinancialValue("income", "net_income", FY24, Decimal("50")),
        ]

    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)


# 2. No estimates without login
def test_estimates_requires_login(client, fake_history, fake_peers):
    response = client.get("/companies/SAMPLE/estimates")
    assert response.status_code == 401


# 3. The estimates and the grid
def test_estimates(client, fake_history, fake_peers):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/sample/estimates", headers=headers)
    assert response.status_code == 200

    body = response.json()
    assert body["ticker"] == "SAMPLE"
    assert body["source"] == "Test data"
    assert body["fetched_at"] is not None
    assert "Not a price target" in body["note"]
    assert body["estimates"]["period_end"] == "2027-03-31"
    assert body["estimates"]["based_on_period_end"] == "2026-03-31"

    # base: revenue 1210 x 1.10 = 1331, profit 10% = 133.1, EPS = 133.1 / 20 shares = 6.66
    base = body["estimates"]["scenarios"][1]
    assert base["name"] == "base"
    assert Decimal(base["revenue"]) == Decimal("1331")
    assert Decimal(base["eps"]) == Decimal("6.66")

    # own P/E = price 50 / EPS 5 = 10. The fake price goes up by 1 with every new
    # company, and the company itself is fetched once (its price is used again within
    # a minute), so the peers have the prices 51, 52, 53 and the P/E 10.2, 10.4, 10.6
    labels = [multiple["label"] for multiple in body["multiples"]]
    assert labels == ["own current P/E", "peer median P/E"]
    assert Decimal(body["multiples"][0]["pe"]) == Decimal("10")
    assert Decimal(body["multiples"][1]["pe"]) == Decimal("10.4")

    # grid: base EPS 6.66 x 10 = 66.60 and 6.66 x 10.4 = 69.26
    base_row = body["grid"][1]
    assert base_row["scenario"] == "base"
    assert Decimal(base_row["cells"][0]["implied_price"]) == Decimal("66.60")
    assert Decimal(base_row["cells"][1]["implied_price"]) == Decimal("69.26")


# 4. Too little history: no scenarios and an empty grid, never guessed numbers
def test_estimates_not_enough_history(client, fake_market, fake_peers):
    headers = login_as(client, "a@example.com")
    body = client.get("/companies/SAMPLE/estimates", headers=headers).json()

    assert body["estimates"]["method"] == "not enough history"
    assert body["estimates"]["scenarios"] == []
    assert body["grid"] == []


# 5. The screener fails: the estimates still come, only without the peer P/E
def test_estimates_without_peers(client, fake_history, fake_peers):
    fake_peers["fail"] = True
    headers = login_as(client, "a@example.com")
    body = client.get("/companies/SAMPLE/estimates", headers=headers).json()

    labels = [multiple["label"] for multiple in body["multiples"]]
    assert labels == ["own current P/E"]
    assert len(body["grid"]) == 3
    assert len(body["grid"][0]["cells"]) == 1


# 6. Unknown company
def test_estimates_unknown_company(client, fake_history, fake_peers):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/NOPE/estimates", headers=headers)
    assert response.status_code == 404


# 7. A loss or a missing EPS gives an empty cell, never a negative price
def test_grid_empty_cells():
    def scenario(name, eps):
        one = Decimal("1")
        return Scenario(name, "test data", one, one, one, one, eps)

    scenarios = [
        scenario("bear", Decimal("-2")),
        scenario("base", None),
        scenario("bull", Decimal("4")),
    ]
    grid = valuation_service.calculate_grid(
        scenarios, [Multiple("own current P/E", Decimal("10"))]
    )

    assert grid[0].cells[0].implied_price is None
    assert grid[1].cells[0].implied_price is None
    assert grid[2].cells[0].implied_price == Decimal("40")

# The second set of estimates: growth pooled from the peers, margin of the company itself
def test_estimates_have_a_peer_based_set(client, fake_history, fake_peers):
    headers = login_as(client, "a@example.com")
    body = client.get("/companies/SAMPLE/estimates", headers=headers).json()

    # every fake peer grew 10% in both years: 3 peers x 2 figures = 6 figures
    peer_estimates = body["peer_estimates"]
    assert peer_estimates["method"].startswith("peer growth: 6 yearly revenue growth figures of 3 peers")
    base = peer_estimates["scenarios"][1]
    assert Decimal(base["revenue_growth_pct"]) == Decimal("10")
    assert Decimal(base["revenue"]) == Decimal("1331")
    assert base["basis"] == "median of peer growth and of own margin in the last 3 years"
    # no peer has an uploaded file here
    assert body["peer_uploads_used"] == 0
    # the second set has its own grid, on the same P/E values
    assert body["peer_grid"][1]["scenario"] == "base"
    assert len(body["peer_grid"][1]["cells"]) == 2
    # the first set is still there, unchanged
    assert Decimal(body["estimates"]["scenarios"][1]["eps"]) == Decimal("6.66")


# The screener fails: the first set still comes, the peer-based set is empty
def test_no_peer_based_set_without_peers(client, fake_history, fake_peers):
    fake_peers["fail"] = True
    headers = login_as(client, "a@example.com")
    body = client.get("/companies/SAMPLE/estimates", headers=headers).json()

    assert len(body["estimates"]["scenarios"]) == 3
    assert body["peer_estimates"]["method"] == "not enough peer history"
    assert body["peer_estimates"]["scenarios"] == []
    assert body["peer_grid"] == []
