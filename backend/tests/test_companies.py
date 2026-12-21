# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import (
    CompanyNotFoundError,
    CompanyProfile,
    FinancialValue,
)
from tests.test_chat import login_as

import pytest
from langchain_core.messages import AIMessage

from app.integrations import llm_client, market_data_client

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)


# 2. FAKE market data fixture (tests only): no real Yahoo call is made.
#    Every ticker that was asked for is saved in the "calls" list.
@pytest.fixture
def fake_market(monkeypatch):
    calls = []

    def fake_profile(ticker):
        calls.append(ticker)
        if ticker == "NOPE":
            raise CompanyNotFoundError("No company found")
        return CompanyProfile(
            ticker=ticker,
            name="Sample Company (test data)",
            exchange="TEST",
            currency="INR",
            sector=None,
            industry=None,
            price=Decimal("50"),
            price_time=datetime.now(timezone.utc),
            shares_outstanding=20,
            week52_high=Decimal("60"),
            week52_low=Decimal("40"),
            source="Test data",
            fetched_at=datetime.now(timezone.utc),
        )

    def fake_values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "net_income", FY26, Decimal("100")),
            FinancialValue("income", "eps_basic", FY26, Decimal("5")),
            FinancialValue("income", "revenue", FY25, Decimal("800")),
        ]

    monkeypatch.setattr(market_data_client, "get_company_profile", fake_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)
    return calls


# 3. No summary without login
def test_summary_requires_login(client, fake_market):
    response = client.get("/companies/SAMPLE/summary")
    assert response.status_code == 401
    assert fake_market == []


# 4. The summary has the profile, the valuation and the yearly ratios
def test_summary(client, fake_market):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/sample/summary", headers=headers)
    assert response.status_code == 200

    body = response.json()
    assert body["company"]["ticker"] == "SAMPLE"
    assert body["company"]["source"] == "Test data"
    assert Decimal(body["valuation"]["pe"]) == Decimal("10")
    assert Decimal(body["valuation"]["market_cap"]) == Decimal("1000")

    latest = body["years"][0]
    assert latest["period_end"] == "2026-03-31"
    assert Decimal(latest["net_margin_pct"]) == Decimal("10")
    assert Decimal(latest["revenue_growth_pct"]) == Decimal("25")
    assert latest["ebitda"] is None


# 5. The second request is answered from the database, not from Yahoo
def test_summary_uses_saved_data(client, fake_market):
    headers = login_as(client, "a@example.com")
    client.get("/companies/SAMPLE/summary", headers=headers)
    client.get("/companies/SAMPLE/summary", headers=headers)
    assert fake_market == ["SAMPLE"]


# 6. Unknown ticker gives 404
def test_summary_unknown_company(client, fake_market):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/NOPE/summary", headers=headers)
    assert response.status_code == 404





# 7. Chat tool: the LLM asks for two companies, the tool results go back to the LLM
def test_chat_uses_company_tool(client, fake_market, monkeypatch):
    calls = []

    def fake_generate(messages, tools=None):
        calls.append(list(messages))
        if len(calls) == 1:
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_company_summary",
                        "args": {"ticker": "SAMPLE"},
                        "id": "call_1",
                    },
                    {
                        "name": "get_company_summary",
                        "args": {"ticker": "NOPE"},
                        "id": "call_2",
                    },
                ],
            )
        else:
            message = AIMessage(content="The P/E is 10.00")
        return llm_client.LLMResult(
            text=message.content,
            input_tokens=10,
            output_tokens=5,
            model="fake-model",
            message=message,
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    headers = login_as(client, "a@example.com")

    response = client.post(
        "/chat", json={"message": "What is the P/E of SAMPLE?"}, headers=headers
    )

    assert response.json()["answer"] == "The P/E is 10.00"
    found, not_found = calls[1][-2], calls[1][-1]
    assert "Sample Company (test data)" in found.content
    assert "P/E: 10.00" in found.content
    assert "Source: Test data" in found.content
    assert not_found.content == "Error: no company found for ticker NOPE"