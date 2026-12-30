# Tests for the two checks of the market data itself.
# Written after real runs showed two things:
# 1. Infosys trades in INR and reports in USD. EPS (USD) divided into the price (INR)
#    gave a P/E of 1,337.65; for TSMC (TWD and USD) it gave 1.06.
# 2. For HDFC Bank the market data states equity twice, a third apart.
# Nothing here calls Yahoo: the market data is replaced by sample data.

# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import CompanyProfile, FinancialValue, PeerList, PeerMatch
from app.models.organization import Organization
from app.repositories import company_repository, financial_upload_repository
from app.services import (
    company_service,
    peer_service,
    report_material_service,
    valuation_service,
)
from app.tools import company_tools
from tests.test_chat import login_as
from tests.test_usage import create_test_user

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)


# 2. FAKE market data (tests only). "setup" says, per ticker, the currency of the
#    statements, the book value per share and the equity of the balance sheet.
@pytest.fixture
def market(monkeypatch):
    setup = {"statement_currency": {}, "book_value": {}, "equity": {}}

    def fake_profile(ticker):
        return CompanyProfile(
            ticker=ticker,
            name=f"{ticker} Company (test data)",
            exchange="TEST",
            currency="INR",
            sector=None,
            industry=None,
            price=Decimal("1000"),
            price_time=datetime.now(timezone.utc),
            shares_outstanding=10,
            week52_high=Decimal("1200"),
            week52_low=Decimal("800"),
            source="Test data",
            fetched_at=datetime.now(timezone.utc),
            financial_currency=setup["statement_currency"].get(ticker, "INR"),
            book_value_per_share=setup["book_value"].get(ticker),
        )

    def fake_values(ticker):
        equity = setup["equity"].get(ticker, Decimal("1000"))
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1210")),
            FinancialValue("income", "net_income", FY26, Decimal("121")),
            FinancialValue("income", "eps_basic", FY26, Decimal("50")),
            FinancialValue("balance", "total_equity", FY26, equity),
            FinancialValue("balance", "shares", FY26, Decimal("10")),
            FinancialValue("income", "revenue", FY25, Decimal("1100")),
            FinancialValue("income", "net_income", FY25, Decimal("110")),
            FinancialValue("income", "revenue", FY24, Decimal("1000")),
            FinancialValue("income", "net_income", FY24, Decimal("50")),
        ]

    def fake_find_peers(ticker):
        peers = [
            PeerMatch(ticker="ONE", name="ONE", market_cap=Decimal("9000")),
            PeerMatch(ticker="TWO", name="TWO", market_cap=Decimal("9000")),
            PeerMatch(ticker="USDCO", name="USDCO", market_cap=Decimal("9000")),
        ]
        return PeerList(method="same industry, similar size", peers=peers)

    monkeypatch.setattr(market_data_client, "get_company_profile", fake_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)
    monkeypatch.setattr(market_data_client, "find_peers", fake_find_peers)
    return setup


def make_organization(db) -> int:
    organization = Organization(name="Sample Org (test data)")
    db.add(organization)
    db.commit()
    return organization.id


# 3. The profile reads both new fields from the market data
def test_the_profile_reads_the_statement_currency_and_the_book_value(monkeypatch):
    class FakeTicker:
        def __init__(self, ticker):
            self.info = {
                "longName": "Sample Software Limited",
                "currency": "INR",
                "financialCurrency": "USD",
                "bookValue": 240.59,
            }

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)

    profile = market_data_client.get_company_profile("sample.ns")

    assert profile.currency == "INR"
    assert profile.financial_currency == "USD"
    assert profile.book_value_per_share == Decimal("240.59")
    # this market data names no country
    assert profile.country is None


#    The country of the company is read and saved with the company. The industry
#    section of a report searches the web for "<industry> industry in <country>".
def test_the_country_of_a_company_is_read_and_saved(db_session, monkeypatch):
    class FakeTicker:
        def __init__(self, ticker):
            self.info = {"longName": "Sample Software Limited", "currency": "INR", "country": "India"}

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)

    profile = market_data_client.get_company_profile("sample.ns")
    assert profile.country == "India"

    company = company_repository.save_company(db_session, profile)
    db_session.commit()
    assert company_repository.get_company_by_ticker(db_session, "SAMPLE.NS").country == "India"

    # a company that was saved with a country keeps up with the market data
    profile.country = None
    company_repository.save_company(db_session, profile)
    assert company.country is None


def test_both_fields_are_saved_with_the_company(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    market["book_value"]["SAMPLE"] = Decimal("240.59")

    company_service.get_company(db_session, "SAMPLE")

    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.financial_currency == "USD"
    assert saved.book_value_per_share == Decimal("240.5900")


# 4. One currency: nothing changes
def test_one_currency_gives_a_pe_and_no_warning(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe == Decimal("20.00")
    assert summary["statement_currency"] == "INR"
    assert summary["warnings"] == []
    assert summary["financials"].notes == []


def test_a_company_without_a_statement_currency_is_not_mixed(db_session, market):
    market["statement_currency"]["SAMPLE"] = None

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe == Decimal("20.00")
    assert summary["statement_currency"] == "INR"


# 5. Two currencies: no P/E, and the reader is told why
def test_two_currencies_give_no_pe(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    valuation = summary["valuation"]
    assert valuation.pe is None
    assert valuation.trailing_pe is None
    # the EPS itself is still there, and so is the market cap in the price currency
    assert valuation.eps == Decimal("50")
    assert valuation.market_cap == Decimal("10000.00")
    assert summary["statement_currency"] == "USD"
    assert len(summary["warnings"]) == 1
    assert "statements of this company are in USD" in summary["warnings"][0]
    assert "share price is in INR" in summary["warnings"][0]
    assert summary["financials"].notes == summary["warnings"]


def test_the_summary_route_shows_both_currencies(client, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert body["company"]["currency"] == "INR"
    assert body["company"]["financial_currency"] == "USD"
    assert body["statement_currency"] == "USD"
    assert body["valuation"]["pe"] is None
    assert "share price is in INR" in body["financials"]["notes"][0]


def test_the_chat_text_names_both_currencies(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"

    text = company_tools.format_summary(company_service.get_company_summary(db_session, "SAMPLE"))

    assert "Currency of the share price and the market cap: INR" in text
    assert "Currency of the financial statements and the EPS: USD" in text
    assert "P/E: None" in text
    # a USD amount is written in million, not in crore
    assert "revenue 0.00 million" in text


# 6. Two currencies and an uploaded file: the file is used alone, and its P/E stands
def test_with_an_uploaded_file_the_market_statements_are_left_out(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    company = company_service.get_company(db_session, "SAMPLE")
    financial_upload_repository.save_upload(
        db_session,
        organization_id=user.organization_id,
        company_id=company.id,
        uploaded_by=user.id,
        filename="sample.xlsx",
        file_hash="0" * 64,
        company_name_in_file="Sample",
        source="Screener Excel (uploaded)",
        values=[
            FinancialValue("income", "revenue", FY26, Decimal("100000")),
            FinancialValue("income", "eps_basic", FY26, Decimal("40")),
        ],
    )
    db_session.commit()

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    # price 1000 INR / EPS 40 INR from the file
    assert summary["valuation"].pe == Decimal("25.00")
    assert summary["statement_currency"] == "INR"
    assert summary["warnings"] == []
    # nothing of the USD statements was filled in: no net income, no second year
    assert [year.period_end for year in summary["years"]] == [FY26]
    assert summary["years"][0].net_income is None
    assert summary["financials"].filled_from_market == []
    notes = summary["financials"].notes
    # no average exchange rate is saved in this test, so the file could not be checked
    # against the USD statements (see test_file_check_two_currencies.py)
    assert len(notes) == 2
    assert "could not be checked against market data" in notes[0]
    assert "nothing was filled in from them" in notes[1]


# 7. The equity check
def test_a_balance_sheet_far_above_the_book_value_is_reported(db_session, market):
    # balance sheet: 1500 / 10 shares = 150 per share; book value 100 per share
    market["equity"]["SAMPLE"] = Decimal("1500")
    market["book_value"]["SAMPLE"] = Decimal("100")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert len(summary["warnings"]) == 1
    warning = summary["warnings"][0]
    assert "two equity figures that do not agree" in warning
    assert "150.00 per share in the balance sheet of the year ended 2026-03-31" in warning
    assert "book value of 100.00 per share" in warning
    assert summary["financials"].notes == [warning]
    # the numbers themselves are not changed
    assert summary["years"][0].roe_pct == Decimal("8.07")


def test_a_small_gap_is_not_reported(db_session, market):
    # 1200 / 10 = 120 per share against 100: inside the limit of 25%
    market["equity"]["SAMPLE"] = Decimal("1200")
    market["book_value"]["SAMPLE"] = Decimal("100")

    assert company_service.get_company_summary(db_session, "SAMPLE")["warnings"] == []


def test_a_book_value_above_the_balance_sheet_is_not_reported(db_session, market):
    # normal for a growing company: the book value is the newer number
    market["equity"]["SAMPLE"] = Decimal("1000")
    market["book_value"]["SAMPLE"] = Decimal("180")

    assert company_service.get_company_summary(db_session, "SAMPLE")["warnings"] == []


def test_no_book_value_means_no_check(db_session, market):
    market["equity"]["SAMPLE"] = Decimal("5000")

    assert company_service.get_company_summary(db_session, "SAMPLE")["warnings"] == []


# 8. The peer table: a peer in two currencies has no P/E and stays out of the median
def test_a_peer_in_two_currencies_has_no_pe_and_a_warning(db_session, market):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["ONE"].pe == Decimal("20.00")
    assert by_ticker["ONE"].warnings == []
    assert by_ticker["USDCO"].pe is None
    assert "share price is in INR" in by_ticker["USDCO"].warnings[0]
    # the median is of the two peers that have a P/E
    assert comparison.median.pe == Decimal("20.00")
    # margins and growth are inside one currency, so they are still shown
    assert by_ticker["USDCO"].net_margin_pct == Decimal("10.00")


def test_the_peer_route_and_the_report_lines_show_the_warning(client, db_session, market):
    market["statement_currency"]["USDCO"] = "USD"
    market["equity"]["TWO"] = Decimal("1500")
    market["book_value"]["TWO"] = Decimal("100")
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/peers", headers=headers).json()

    warnings = {row["ticker"]: row["warnings"] for row in body["peers"]}
    assert warnings["ONE"] == []
    assert "two equity figures" in warnings["TWO"][0]
    assert "share price is in INR" in warnings["USDCO"][0]

    # the same warnings as lines for the report writer and for the chat
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)
    material = {}
    report_material_service.add_peer_facts(material, comparison)
    notes = [
        source.text
        for source in material[report_material_service.PEERS]
        if source.text.startswith("Note about")
    ]
    assert len(notes) == 3
    assert notes[0].startswith("Note about TWO Company (test data) (TWO): The market data gives two")
    assert notes[1].startswith("Note about USDCO Company (test data) (USDCO): The financial statements")
    # no average exchange rate in this test: the USD growth is left out, with a note
    # (see test_file_check_two_currencies.py, section 9)
    assert notes[2] == (
        "Note about USDCO Company (test data) (USDCO): The revenue growth of this company "
        "is measured in USD and could not be converted into INR, so it is left out."
    )
    assert "Note about USDCO Company (test data): The financial statements" in (
        company_tools.format_peers(comparison)
    )


# 9. Estimates: amounts in the statement currency, and no grid across two currencies
def test_estimates_in_two_currencies_have_no_grid(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.estimates.scenarios != []
    assert report.currency == "USD"
    assert report.multiples == []
    for row in report.grid:
        assert row.cells == []
    assert "another currency than its share price" in report.note


def test_estimates_in_one_currency_keep_their_grid(db_session, market):
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.currency == "INR"
    assert [multiple.label for multiple in report.multiples] == ["own current P/E", "peer median P/E"]
    assert "another currency" not in report.note


# 10. The report lines name both currencies and label statement amounts correctly
def test_the_report_lines_name_both_currencies(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    texts = [source.text for group in material.values() for source in group]
    company_line = texts[0]
    assert "currency of the share price and the market cap: INR" in company_line
    assert "currency of the financial statements: USD" in company_line
    # no P/E line at all
    assert not [text for text in texts if text.startswith("P/E")]
    # a USD amount is written in million; the INR market cap in crore. With two
    # currencies in one report, every amount also names its currency.
    assert "Revenue, FY2026 (year ended 2026-03-31): 0.00 million USD" in texts
    assert [text for text in texts if text.startswith("Market cap:")] == [
        "Market cap: 0.00 crore INR"
    ]
    assert [text for text in texts if text.startswith("Note: The financial statements")]
