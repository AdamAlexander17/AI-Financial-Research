# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.services import company_service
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
#  Every ticker whose financial statements were fetched is saved in the "calls" list.
@pytest.fixture
def fake_market(monkeypatch):
    calls = []
    profile_calls = []

    def fake_profile(ticker):
        if ticker == "NOPE":
            raise CompanyNotFoundError("No company found")
        # the price goes up by 1 on every call, so tests can see a fresh price
        price = Decimal("50") + len(profile_calls)
        profile_calls.append(ticker)
        return CompanyProfile(
            ticker=ticker,
            name="Sample Company (test data)",
            exchange="TEST",
            currency="INR",
            sector=None,
            industry=None,
            price=price,
            price_time=datetime.now(timezone.utc),
            shares_outstanding=20,
            week52_high=Decimal("60"),
            week52_low=Decimal("40"),
            source="Test data",
            fetched_at=datetime.now(timezone.utc),
        )

    def fake_values(ticker):
        calls.append(ticker)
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


# 5. Second request after the price is a minute old: the statements come from the
#    database, the price is fetched again
def test_summary_fresh_price_saved_statements(client, fake_market, monkeypatch):
    # 0 seconds: every price counts as old
    monkeypatch.setattr(company_service, "PRICE_CACHE_SECONDS", 0)
    headers = login_as(client, "a@example.com")
    first = client.get("/companies/SAMPLE/summary", headers=headers)
    second = client.get("/companies/SAMPLE/summary", headers=headers)

    assert fake_market == ["SAMPLE"]
    assert Decimal(first.json()["company"]["price"]) == Decimal("50")
    assert Decimal(second.json()["company"]["price"]) == Decimal("51")


#    Second request within the same minute: the same price, no second call for it.
#    One report asks for a company several times; it must get one price.
def test_summary_within_a_minute_uses_the_same_price(client, fake_market):
    headers = login_as(client, "a@example.com")
    first = client.get("/companies/SAMPLE/summary", headers=headers)
    second = client.get("/companies/SAMPLE/summary", headers=headers)

    assert fake_market == ["SAMPLE"]
    assert Decimal(first.json()["company"]["price"]) == Decimal("50")
    assert Decimal(second.json()["company"]["price"]) == Decimal("50")
    assert first.json()["company"]["fetched_at"] == second.json()["company"]["fetched_at"]


# 6. Unknown ticker gives 404
def test_summary_unknown_company(client, fake_market):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/NOPE/summary", headers=headers)
    assert response.status_code == 404





# 7. Chat tool: the LLM asks for two companies, the tool results go back to the LLM
def test_chat_uses_company_tool(client, fake_market, monkeypatch):
    calls = []

    def fake_generate(messages, tools=None, max_tokens=None):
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
    assert "Profile and price source: Test data" in found.content
    assert "Yearly numbers source: Test data" in found.content
    assert not_found.content == "Error: no company found for ticker NOPE"



# 8. FAKE search fixture (tests only): replaces the Yahoo search with sample results
@pytest.fixture
def fake_search(monkeypatch):
    class FakeSearch:
        def __init__(self, query, max_results=8):
            self.quotes = [
                {
                    "symbol": "SAMPLE.NS",
                    "longname": "Sample Company (test data)",
                    "quoteType": "EQUITY",
                    "exchDisp": "NSE",
                },
                {
                    "symbol": "SAMPLE=F",
                    "shortname": "Sample futures (test data)",
                    "quoteType": "FUTURE",
                    "exchDisp": "CME",
                },
            ]

    monkeypatch.setattr(market_data_client.yf, "Search", FakeSearch)


# 9. No search without login
def test_search_requires_login(client, fake_search):
    response = client.get("/companies/search?q=sample")
    assert response.status_code == 401


# 10. Search returns shares only: the futures result is filtered out
def test_search_returns_only_shares(client, fake_search):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/search?q=sample", headers=headers)

    assert response.status_code == 200
    assert response.json() == [
        {
            "ticker": "SAMPLE.NS",
            "name": "Sample Company (test data)",
            "exchange": "NSE",
        }
    ]


# 11. A one letter search is not allowed
def test_search_needs_two_letters(client, fake_search):
    headers = login_as(client, "a@example.com")
    response = client.get("/companies/search?q=a", headers=headers)
    assert response.status_code == 422

# A bank, lender or insurer: the ratios without meaning are not shown, and a note says why
def test_summary_of_a_bank_hides_ratios_without_meaning(client, fake_market, monkeypatch):
    from app.services import company_service

    # the fake market, but the company is a bank and has debt and equity numbers
    sample_profile = market_data_client.get_company_profile

    def bank_profile(ticker):
        profile = sample_profile(ticker)
        profile.industry = "Banks - Regional"
        return profile

    def bank_values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "net_income", FY26, Decimal("100")),
            FinancialValue("balance", "total_equity", FY26, Decimal("500")),
            FinancialValue("balance", "total_debt", FY26, Decimal("6000")),
        ]

    monkeypatch.setattr(market_data_client, "get_company_profile", bank_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", bank_values)
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    latest = body["years"][0]
    assert latest["debt_to_equity"] is None
    assert latest["roce_pct"] is None
    assert latest["ebitda_margin_pct"] is None
    # these still work
    assert latest["net_margin_pct"] == "10.00"
    assert latest["roe_pct"] == "20.00"
    assert body["financials"]["notes"] == [company_service.LENDER_NOTE]


# Which industries count as lenders
def test_is_lender():
    from types import SimpleNamespace

    from app.services import company_service

    for industry in ["Banks - Regional", "Banks - Diversified", "Mortgage Finance", "Insurance - Life"]:
        assert company_service.is_lender(SimpleNamespace(industry=industry), []) is True
    # an insurance broker sells a service, it does not lend: its ratios stay
    for industry in ["Auto Parts", "Insurance Brokers", "Asset Management", None]:
        assert company_service.is_lender(SimpleNamespace(industry=industry), []) is False


# "Credit Services" holds lenders and payment networks: interest paid tells them apart
def test_is_lender_in_the_mixed_industry():
    from types import SimpleNamespace

    from app.services import company_service

    company = SimpleNamespace(industry="Credit Services")

    def records(interest):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "interest_expense", FY26, Decimal(interest)),
        ]

    # a lender: interest is 35% of revenue
    assert company_service.is_lender(company, records("350")) is True
    # a payment network: interest is 2% of revenue
    assert company_service.is_lender(company, records("20")) is False
    # the limit itself is 10%
    assert company_service.is_lender(company, records("100")) is True
    # no numbers to decide with: the ratios are hidden, to be safe
    assert company_service.is_lender(company, []) is True


# Fake market data with four quarters (test data), for the trailing P/E
def market_with_quarters(monkeypatch, newest_quarter_profit: str = "30"):
    from datetime import date

    def values(ticker):
        ends = [date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31), date(2025, 12, 31)]
        profits = [newest_quarter_profit, "20", "40", "30"]
        result = [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "net_income", FY26, Decimal("100")),
            FinancialValue("income", "eps_basic", FY26, Decimal("5")),
            FinancialValue("income", "revenue", FY25, Decimal("800")),
        ]
        for end, profit in zip(ends, profits):
            result.append(FinancialValue("quarter", "quarterly_net_income", end, Decimal(profit)))
        return result

    monkeypatch.setattr(market_data_client, "get_financial_values", values)


# Without an uploaded file the trailing P/E comes from the quarters of the market data,
# and the quarters never show up as extra years
def test_summary_has_a_trailing_pe_from_market_quarters(client, fake_market, monkeypatch):
    market_with_quarters(monkeypatch)
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    # 30 + 20 + 40 + 30 = 120 profit, 20 shares -> trailing EPS 6
    assert Decimal(body["valuation"]["trailing_eps"]) == Decimal("6")
    assert body["valuation"]["trailing_period_end"] == "2026-09-30"
    assert body["valuation"]["trailing_source"] == "Test data"
    assert body["valuation"]["trailing_pe"] is not None
    # two years of yearly numbers, exactly as without quarters
    assert [year["period_end"] for year in body["years"]] == ["2026-03-31", "2025-03-31"]


# No quarters anywhere: the trailing fields are empty and no source is named
def test_summary_without_quarters_has_no_trailing_pe(client, fake_market):
    headers = login_as(client, "a@example.com")

    valuation = client.get("/companies/SAMPLE/summary", headers=headers).json()["valuation"]

    assert valuation["trailing_pe"] is None
    assert valuation["trailing_source"] is None


# The market data has no live share count (real case: some large companies). The count
# of the newest balance sheet is used, so the market cap is not lost.
def test_share_count_falls_back_to_the_balance_sheet(client, fake_market, monkeypatch):
    real_profile = market_data_client.get_company_profile

    def profile_without_shares(ticker):
        profile = real_profile(ticker)
        profile.shares_outstanding = None
        return profile

    def values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "eps_basic", FY26, Decimal("5")),
            FinancialValue("balance", "shares", FY26, Decimal("40")),
            FinancialValue("balance", "shares", FY25, Decimal("30")),
        ]

    monkeypatch.setattr(market_data_client, "get_company_profile", profile_without_shares)
    monkeypatch.setattr(market_data_client, "get_financial_values", values)
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    # price 50 x 40 shares of the newest year
    assert Decimal(body["valuation"]["market_cap"]) == Decimal("2000")
