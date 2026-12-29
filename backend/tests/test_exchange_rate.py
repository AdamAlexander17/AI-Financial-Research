# Tests for the exchange rate between the statement currency and the price currency.
# Infosys reports in USD and trades in INR. Before this, such a company had no P/E and
# no valuation grid at all. Now the EPS is converted with the rate of the day, for the
# P/E, the trailing P/E and the grid only, and every place that shows the result also
# shows the rate, its source and its time. The conversion is only used when the P/E
# it gives fits the P/E the market data states itself (section 5b).
# Two more things are tested here: a currency label of the market data that is proven
# wrong is set aside (section 13), and the market cap of a share priced in pence is
# shown in pounds (section 14).
# Nothing here calls Yahoo: the market data and the rate are FAKE sample data.

# 1. Imports
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import (
    CompanyProfile,
    ExchangeRate,
    FinancialValue,
    MarketDataError,
    PeerList,
    PeerMatch,
)

# the REAL function, taken before the fixture in conftest.py puts "no rate" in its place
from app.integrations.market_data_client import get_exchange_rate as real_get_exchange_rate
from app.models.organization import Organization
from app.repositories import company_repository, financial_upload_repository
from app.services import (
    company_service,
    peer_service,
    report_material_service,
    report_service,
    valuation_service,
)
from app.services.company_service import RateUsed
from app.services.financial_math_service import round_two_places
from app.tools import company_tools
from tests.test_chat import login_as
from tests.test_usage import create_test_user

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)

# the four quarters of the trailing EPS, newest first
QUARTERS = [date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31), date(2025, 12, 31)]

# the FAKE rate of these tests: 1 USD = 2 INR. With a price of 1000 INR and an EPS of
# 50 USD the P/E is 1000 / (50 x 2) = 10. Without the conversion it would be 20.
RATE_TIME = datetime(2026, 12, 28, 10, 4, tzinfo=timezone.utc)
RATE_SOURCE = "Test data rate"
RATE_WORDS = "1 USD = 2 INR (Test data rate, rate of 2026-12-28 10:04 UTC)"


# 2. FAKE market data (tests only). "setup" says, per ticker, the currency of the
#    statements, the currency of the share price, the EPS of the newest year, the
#    P/E the market data states itself (12 when a test says nothing) and the revenue
#    of the last twelve months it states itself (1210, the revenue of the newest year,
#    when a test says nothing).
@pytest.fixture
def market(monkeypatch):
    setup = {
        "statement_currency": {},
        "price_currency": {},
        "eps": {},
        "market_pe": {},
        "trailing_revenue": {},
    }

    def fake_profile(ticker):
        price_currency = setup["price_currency"].get(ticker, "INR")
        return CompanyProfile(
            ticker=ticker,
            name=f"{ticker} Company (test data)",
            exchange="TEST",
            currency=price_currency,
            sector=None,
            industry=None,
            price=Decimal("1000"),
            price_time=datetime.now(timezone.utc),
            shares_outstanding=10,
            week52_high=Decimal("1200"),
            week52_low=Decimal("800"),
            source="Test data",
            fetched_at=datetime.now(timezone.utc),
            financial_currency=setup["statement_currency"].get(ticker, price_currency),
            book_value_per_share=None,
            market_trailing_pe=setup["market_pe"].get(ticker, Decimal("12")),
            market_trailing_revenue=setup["trailing_revenue"].get(ticker, Decimal("1210")),
        )

    def fake_values(ticker):
        eps = setup["eps"].get(ticker, Decimal("50"))
        values = [
            FinancialValue("income", "revenue", FY26, Decimal("1210")),
            FinancialValue("income", "net_income", FY26, Decimal("121")),
            FinancialValue("income", "eps_basic", FY26, eps),
            FinancialValue("balance", "total_equity", FY26, Decimal("1000")),
            FinancialValue("balance", "shares", FY26, Decimal("10")),
            FinancialValue("income", "revenue", FY25, Decimal("1100")),
            FinancialValue("income", "net_income", FY25, Decimal("110")),
            FinancialValue("income", "revenue", FY24, Decimal("1000")),
            FinancialValue("income", "net_income", FY24, Decimal("50")),
        ]
        # four quarters with a fifth of the yearly EPS each: 10 each, a trailing EPS of 40
        for quarter_end in QUARTERS:
            values.append(FinancialValue("quarter", "quarterly_eps", quarter_end, eps / 5))
        return values

    def fake_find_peers(ticker):
        peers = [
            PeerMatch(ticker="ONE", name="ONE", market_cap=Decimal("9000")),
            PeerMatch(ticker="USDCO", name="USDCO", market_cap=Decimal("9000")),
        ]
        return PeerList(method="same industry, similar size", peers=peers)

    monkeypatch.setattr(market_data_client, "get_company_profile", fake_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)
    monkeypatch.setattr(market_data_client, "find_peers", fake_find_peers)
    return setup


#    A FAKE exchange rate (tests only): 1 unit of any currency = 2 units of the other.
#    "asked" lists every pair that was asked for, so a test can count the calls.
@pytest.fixture
def fake_rate(monkeypatch):
    asked = []

    def two_for_one(from_currency, to_currency):
        asked.append((from_currency, to_currency))
        return ExchangeRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal("2"),
            rate_time=RATE_TIME,
            source=RATE_SOURCE,
        )

    monkeypatch.setattr(market_data_client, "get_exchange_rate", two_for_one)
    return asked


def make_organization(db) -> int:
    organization = Organization(name="Sample Org (test data)")
    db.add(organization)
    db.commit()
    return organization.id


#    A FAKE Yahoo ticker for the client function: it answers with "info" and writes
#    down which symbol was asked for
def fake_yahoo(monkeypatch, info: dict) -> list:
    symbols = []

    class FakeTicker:
        def __init__(self, symbol):
            symbols.append(symbol)
            self.info = info

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)
    return symbols


# 3. The client function: one pair of currencies -> one rate
def test_the_rate_is_read_from_the_currency_pair(monkeypatch):
    # 1798452240 seconds after 1970 = 2026-12-28 10:04 UTC
    symbols = fake_yahoo(
        monkeypatch, {"regularMarketPrice": 93.495, "regularMarketTime": 1798452240}
    )

    rate = real_get_exchange_rate("USD", "INR")

    assert symbols == ["USDINR=X"]
    assert rate.from_currency == "USD"
    assert rate.to_currency == "INR"
    assert rate.rate == Decimal("93.495")
    assert rate.rate_time == RATE_TIME
    assert rate.source == "Yahoo Finance"


def test_a_price_in_pence_gets_the_rate_times_one_hundred(monkeypatch):
    # Shell reports in USD and trades in London in pence ("GBp"): 1 USD = 0.8 GBP = 80 pence
    symbols = fake_yahoo(monkeypatch, {"regularMarketPrice": 0.8, "regularMarketTime": 1798452240})

    rate = real_get_exchange_rate("USD", "GBp")

    # the pair is asked for in pounds, the answer is in pence
    assert symbols == ["USDGBP=X"]
    assert rate.rate == Decimal("80.0")
    assert rate.to_currency == "GBp"


def test_statements_in_a_small_unit_get_the_rate_divided_by_one_hundred(monkeypatch):
    # 1 ZAR = 0.05 USD, so one South African cent ("ZAc") = 0.0005 USD
    symbols = fake_yahoo(monkeypatch, {"regularMarketPrice": 0.05, "regularMarketTime": 1798452240})

    rate = real_get_exchange_rate("ZAc", "USD")

    assert symbols == ["ZARUSD=X"]
    assert rate.rate == Decimal("0.0005")


def test_pence_and_pounds_need_no_market_rate(monkeypatch):
    # a UK company: statements in pounds, share price in pence. 100 pence are one pound.
    symbols = fake_yahoo(monkeypatch, {})

    rate = real_get_exchange_rate("GBP", "GBp")

    assert symbols == []
    assert rate.rate == Decimal("100")
    # a definition has no time, and its source says what it is
    assert rate.rate_time is None
    assert rate.source == "Definition of the currency unit"


def test_a_rate_without_a_time_is_still_a_rate(monkeypatch):
    fake_yahoo(monkeypatch, {"regularMarketPrice": 93.495})

    rate = real_get_exchange_rate("USD", "INR")

    assert rate.rate == Decimal("93.495")
    assert rate.rate_time is None


@pytest.mark.parametrize("info", [{}, {"regularMarketPrice": None}, {"regularMarketPrice": 0}])
def test_no_usable_rate_is_an_error(monkeypatch, info):
    # an unknown pair comes back from Yahoo without a price. A rate of 0 would make
    # every P/E a division by zero.
    fake_yahoo(monkeypatch, info)

    with pytest.raises(MarketDataError, match="No exchange rate found for USDXXX=X"):
        real_get_exchange_rate("USD", "XXX")


def test_a_failing_market_data_call_is_an_error(monkeypatch):
    class BrokenTicker:
        def __init__(self, symbol):
            raise ConnectionError("no network (test)")

    monkeypatch.setattr(market_data_client.yf, "Ticker", BrokenTicker)

    with pytest.raises(MarketDataError, match="Could not fetch the exchange rate USDINR=X"):
        real_get_exchange_rate("USD", "INR")


# 4. The rate is fetched and saved together with the price
def test_the_rate_is_saved_with_the_company(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"

    company_service.get_company(db_session, "SAMPLE")

    # asked once, from the statement currency to the price currency
    assert fake_rate == [("USD", "INR")]
    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.exchange_rate == Decimal("2")
    assert saved.exchange_rate_time == RATE_TIME
    assert saved.exchange_rate_source == RATE_SOURCE


def test_a_company_with_one_currency_asks_for_no_rate(db_session, market, fake_rate):
    company_service.get_company(db_session, "SAMPLE")

    assert fake_rate == []
    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.exchange_rate is None
    assert saved.exchange_rate_time is None
    assert saved.exchange_rate_source is None


def test_a_company_without_a_statement_currency_asks_for_no_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = None

    company_service.get_company(db_session, "SAMPLE")

    assert fake_rate == []


def test_the_rate_is_used_again_while_the_price_is_fresh(db_session, market, fake_rate):
    # one report asks for the same company several times within seconds. The price is
    # kept for one minute, and the rate with it, so every P/E of the report agrees.
    market["statement_currency"]["SAMPLE"] = "USD"

    company_service.get_company(db_session, "SAMPLE")
    company_service.get_company(db_session, "SAMPLE")
    company_service.get_company_summary(db_session, "SAMPLE")

    assert fake_rate == [("USD", "INR")]


def test_a_new_price_gets_a_new_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    company = company_service.get_company(db_session, "SAMPLE")
    # make the saved price two minutes old
    company.fetched_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    db_session.commit()

    company_service.get_company(db_session, "SAMPLE")

    assert fake_rate == [("USD", "INR"), ("USD", "INR")]


def test_an_old_rate_is_not_kept_when_the_new_one_cannot_be_fetched(
    db_session, market, fake_rate, monkeypatch
):
    # an old rate next to a new price would give a P/E that looks exact and is not
    market["statement_currency"]["SAMPLE"] = "USD"
    company = company_service.get_company(db_session, "SAMPLE")
    assert company.exchange_rate == Decimal("2")
    company.fetched_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    db_session.commit()

    def no_rate(from_currency, to_currency):
        raise MarketDataError("No exchange rate (test)")

    monkeypatch.setattr(market_data_client, "get_exchange_rate", no_rate)

    # the company itself is still returned: a missing rate does not stop the request
    company = company_service.get_company(db_session, "SAMPLE")

    assert company.exchange_rate is None
    assert company.exchange_rate_time is None
    assert company.exchange_rate_source is None


# 5. The summary: the EPS is converted for the P/E, and for nothing else
def test_the_pe_is_calculated_on_the_converted_eps(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    valuation = summary["valuation"]
    # price 1000 INR / (EPS 50 USD x 2 INR per USD)
    assert valuation.pe == Decimal("10.00")
    # price 1000 INR / (four quarters of 10 USD x 2 INR per USD)
    assert valuation.trailing_pe == Decimal("12.50")
    # the EPS itself stays as the statements give it, in USD
    assert valuation.eps == Decimal("50")
    assert valuation.trailing_eps == Decimal("40.00")
    assert summary["statement_currency"] == "USD"
    # revenue and profit are not converted either
    assert summary["years"][0].revenue == Decimal("1210")
    assert summary["years"][0].net_income == Decimal("121")
    # the market cap needs no rate: price and share count are both of the exchange
    assert valuation.market_cap == Decimal("10000.00")


def test_the_summary_says_which_rate_was_used(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    rate = summary["exchange_rate"]
    assert rate.from_currency == "USD"
    assert rate.to_currency == "INR"
    assert rate.rate == Decimal("2")
    assert rate.rate_time == RATE_TIME
    assert rate.source == RATE_SOURCE

    # one note, and it is also in the notes of the financials
    assert len(summary["warnings"]) == 1
    note = summary["warnings"][0]
    assert "statements of this company are in USD" in note
    assert "share price is in INR" in note
    assert f"the EPS is converted at {RATE_WORDS}." in note
    # the reader is told that it is today's rate, not the rate of the profit's year
    assert "not the rate of the year the profit was earned in" in note
    assert "Every amount from the statements, and the EPS, is shown in USD." in note
    assert summary["financials"].notes == summary["warnings"]


def test_without_a_rate_there_is_no_pe_and_the_reader_is_told_why(db_session, market):
    # the default of the tests: the rate cannot be fetched
    market["statement_currency"]["SAMPLE"] = "USD"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # no P/E at all is better than 1000 INR / 50 USD = 20, which would be wrong
    assert summary["valuation"].pe is None
    assert summary["valuation"].trailing_pe is None
    assert summary["exchange_rate"] is None
    assert len(summary["warnings"]) == 1
    assert summary["no_conversion_reason"] == company_service.NO_RATE
    assert "the exchange rate between them is not available right now" in summary["warnings"][0]


def test_one_currency_has_no_rate_and_no_note(db_session, market, fake_rate):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe == Decimal("20.00")
    assert summary["valuation"].trailing_pe == Decimal("25.00")
    assert summary["exchange_rate"] is None
    assert summary["no_conversion_reason"] is None
    assert summary["warnings"] == []


def test_an_uploaded_file_is_not_converted(db_session, market, fake_rate):
    # the file of the organization is in the currency of the share price already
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

    # the company row holds a rate, but it must not touch the numbers of the file:
    # price 1000 INR / EPS 40 INR
    assert company.exchange_rate == Decimal("2")
    assert summary["valuation"].pe == Decimal("25.00")
    assert summary["exchange_rate"] is None
    assert summary["statement_currency"] == "INR"
    assert summary["warnings"] == []

    # another organization has no file: it gets the market statements, converted
    other = company_service.get_company_summary(db_session, "SAMPLE", make_organization(db_session))
    assert other["valuation"].pe == Decimal("10.00")
    assert other["exchange_rate"].rate == Decimal("2")


def test_pounds_and_pence_give_a_pe(db_session, market, monkeypatch):
    # a UK company: EPS 0.50 pounds, share price 1000 pence. Without the 100 the P/E
    # would be 2,000. The real client function is used: this pair never calls Yahoo.
    monkeypatch.setattr(market_data_client, "get_exchange_rate", real_get_exchange_rate)
    market["price_currency"]["SAMPLE"] = "GBp"
    market["statement_currency"]["SAMPLE"] = "GBP"
    market["eps"]["SAMPLE"] = Decimal("0.5")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # 1000 pence / (0.50 pounds x 100 pence per pound)
    assert summary["valuation"].pe == Decimal("20.00")
    note = summary["warnings"][0]
    assert "converted at 1 GBP = 100 GBp (Definition of the currency unit)." in note
    # 100 pence per pound is not "the rate of the day"
    assert "rate of the day" not in note


# 5b. The check of the conversion. Found on real data: the market data labelled the
#     statements of HCL Technologies as USD while every number was in INR. Converted at
#     93 INR for one USD, a real P/E of 21 became 0.25.
#     So a converted P/E is only shown when it fits the P/E the market data states itself.
@pytest.fixture
def rate_of_93(monkeypatch):
    def ninety_three_for_one(from_currency, to_currency):
        return ExchangeRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal("93"),
            rate_time=RATE_TIME,
            source=RATE_SOURCE,
        )

    monkeypatch.setattr(market_data_client, "get_exchange_rate", ninety_three_for_one)


def test_a_wrong_currency_label_gives_no_pe(db_session, market, rate_of_93):
    # labelled USD, but the EPS of 50 is really in INR: the true P/E is 1000 / 50 = 20,
    # and the market data states 21. Converted, it would be 1000 / (50 x 93) = 0.22.
    # (The label is in doubt here, not proven wrong: the market data's own revenue is
    # the revenue of the statements, so the third proof of section 13 is missing.)
    market["statement_currency"]["SAMPLE"] = "USD"
    market["market_pe"]["SAMPLE"] = Decimal("21")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe is None
    assert summary["valuation"].trailing_pe is None
    # the rate is not shown as "used", and the reason is kept
    assert summary["exchange_rate"] is None
    assert summary["no_conversion_reason"] == company_service.LABEL_IN_DOUBT
    assert len(summary["warnings"]) == 1
    note = summary["warnings"][0]
    # the label is not repeated as a fact
    assert note.startswith(
        "The market data says the financial statements of this company are in USD "
        "and its share price is in INR."
    )
    assert "does not fit the P/E the market data states itself" in note
    assert "the currency label of the statements may be wrong" in note
    assert "read them with care" in note
    # the wrong P/E itself is nowhere in the note
    assert "0.22" not in note
    assert summary["financials"].notes == summary["warnings"]


def test_a_wrong_currency_label_gives_no_grid(db_session, market, rate_of_93):
    market["statement_currency"]["SAMPLE"] = "USD"
    market["market_pe"]["SAMPLE"] = Decimal("21")
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.multiples == []
    for row in report.grid:
        assert row.cells == []
    assert report.exchange_rate is None
    assert "the currency label of the statements may be wrong" in report.note
    assert "there is no grid" in report.note


def test_a_peer_with_a_wrong_currency_label_stays_out_of_the_median(
    db_session, market, rate_of_93
):
    market["statement_currency"]["USDCO"] = "USD"
    market["market_pe"]["USDCO"] = Decimal("21")
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["USDCO"].pe is None
    assert "the currency label of the statements may be wrong" in by_ticker["USDCO"].warnings[0]
    assert comparison.median.pe == Decimal("20.00")


def test_a_right_label_passes_at_a_large_rate(db_session, market, rate_of_93):
    # really in USD: EPS 0.5 USD x 93 = 46.50 INR, P/E 1000 / 46.50 = 21.51
    market["statement_currency"]["SAMPLE"] = "USD"
    market["eps"]["SAMPLE"] = Decimal("0.5")
    market["market_pe"]["SAMPLE"] = Decimal("21")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe == Decimal("21.51")
    assert summary["exchange_rate"].rate == Decimal("93")
    assert summary["no_conversion_reason"] is None


def test_without_a_pe_of_the_market_data_nothing_is_converted(db_session, market, fake_rate):
    # nothing to hold the converted P/E against: a number that cannot be checked is not shown
    market["statement_currency"]["SAMPLE"] = "USD"
    market["market_pe"]["SAMPLE"] = None

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe is None
    assert summary["exchange_rate"] is None
    assert summary["no_conversion_reason"] == company_service.NO_YARDSTICK
    note = summary["warnings"][0]
    assert note.startswith("The financial statements of this company are in USD")
    assert "the converted EPS could not be checked" in note


def test_a_loss_in_two_currencies_is_not_converted_either(db_session, market, fake_rate):
    # no P/E on a loss, so there is nothing to check the conversion with: no grid
    market["statement_currency"]["SAMPLE"] = "USD"
    market["eps"]["SAMPLE"] = Decimal("-5")
    organization_id = make_organization(db_session)

    summary = company_service.get_company_summary(db_session, "SAMPLE")
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert summary["valuation"].pe is None
    assert summary["no_conversion_reason"] == company_service.NO_YARDSTICK
    for row in report.grid:
        assert row.cells == []


def test_one_currency_is_never_checked(db_session, market, fake_rate):
    # the check is only for a converted EPS: here the market data's P/E is far away
    # from ours (20) and nothing happens
    market["market_pe"]["SAMPLE"] = Decimal("500")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].pe == Decimal("20.00")
    assert summary["warnings"] == []


@pytest.mark.parametrize(
    "trailing_pe, pe, market_pe, problem",
    [
        # near the market data's own P/E: fine
        ("14.44", "14.44", "14.56", None),
        # a real difference stays inside the factor of 3 (another twelve months)
        ("8.42", "16.17", "8.92", None),
        # exactly three times apart, both ways: still fine
        ("10", None, "30", None),
        ("30", None, "10", None),
        # more than three times apart, both ways: the label is in doubt
        ("10", None, "30.01", "label"),
        ("30.01", None, "10", "label"),
        # the real case: 0.25 against 20.86
        ("0.27", "0.25", "20.86", "label"),
        # the trailing P/E is the one that is compared, because the market data's is
        # trailing too; the P/E of the last year is only used when there is no other
        ("12", "100", "12", None),
        (None, "12", "12", None),
        (None, "100", "12", "label"),
        # nothing on one side or the other: not checked, so not converted
        (None, None, "12", "yardstick"),
        ("12", "12", None, "yardstick"),
    ],
)
def test_conversion_problem(trailing_pe, pe, market_pe, problem):
    def number(text):
        return None if text is None else Decimal(text)

    valuation = SimpleNamespace(trailing_pe=number(trailing_pe), pe=number(pe))
    expected = {
        None: None,
        "label": company_service.LABEL_IN_DOUBT,
        "yardstick": company_service.NO_YARDSTICK,
    }[problem]

    assert company_service.conversion_problem(valuation, number(market_pe)) == expected


# 5c. The market data's own P/E comes with the profile and is saved with the company
@pytest.mark.parametrize(
    "stated, saved",
    [
        (20.861074, Decimal("20.861074")),
        # the market data writes "Infinity" for a profit of zero; that is no yardstick
        ("Infinity", None),
        (float("inf"), None),
        (float("nan"), None),
        (0, None),
        (-4.2, None),
        (None, None),
        ("not a number", None),
    ],
)
def test_the_profile_reads_the_market_datas_own_pe(monkeypatch, stated, saved):
    fake_yahoo(monkeypatch, {"longName": "Sample Limited", "currency": "INR", "trailingPE": stated})

    profile = market_data_client.get_company_profile("sample.ns")

    assert profile.market_trailing_pe == saved


def test_the_market_datas_own_pe_is_saved_with_the_company(db_session, market):
    market["market_pe"]["SAMPLE"] = Decimal("20.8611")

    company_service.get_company(db_session, "SAMPLE")

    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.market_trailing_pe == Decimal("20.8611")


#     The market data's own revenue of the last twelve months comes the same way.
#     It is only used to check the currency label (section 13).
@pytest.mark.parametrize(
    "stated, saved",
    [
        (14849000000, Decimal("14849000000")),
        (0, None),
        (-5, None),
        (float("nan"), None),
        (None, None),
        ("not a number", None),
    ],
)
def test_the_profile_reads_the_market_datas_own_revenue(monkeypatch, stated, saved):
    fake_yahoo(monkeypatch, {"longName": "Sample Limited", "currency": "INR", "totalRevenue": stated})

    profile = market_data_client.get_company_profile("sample.ns")

    assert profile.market_trailing_revenue == saved


def test_the_market_datas_own_revenue_is_saved_with_the_company(db_session, market):
    market["trailing_revenue"]["SAMPLE"] = Decimal("14849000000")

    company_service.get_company(db_session, "SAMPLE")

    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.market_trailing_revenue == Decimal("14849000000")


# 6. The peer table: a peer in two currencies has a P/E again and counts in the median
def test_a_peer_in_two_currencies_joins_the_median(db_session, market, fake_rate):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["ONE"].pe == Decimal("20.00")
    assert by_ticker["USDCO"].pe == Decimal("10.00")
    # the median of 20 and 10; without the converted peer it would be 20
    assert comparison.median.pe == Decimal("15.00")
    # the note with the rate stands next to the peer
    assert by_ticker["ONE"].warnings == []
    assert f"the EPS is converted at {RATE_WORDS}." in by_ticker["USDCO"].warnings[0]


def test_without_a_rate_the_peer_stays_out_of_the_median(db_session, market):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["USDCO"].pe is None
    assert comparison.median.pe == Decimal("20.00")


# 7. Estimates: the grid is in the currency of the share price
def test_the_grid_is_built_on_the_converted_eps(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    # revenue, net income and EPS in USD; price and grid in INR
    assert report.currency == "USD"
    assert report.price_currency == "INR"
    assert report.exchange_rate.rate == Decimal("2")
    # own P/E 10 (converted); the only peer with a P/E is ONE with 20
    assert [(multiple.label, multiple.pe) for multiple in report.multiples] == [
        ("own current P/E", Decimal("10.00")),
        ("peer median P/E", Decimal("20.00")),
    ]
    assert report.estimates.scenarios != []
    for row, scenario in zip(report.grid, report.estimates.scenarios):
        # the EPS of the row is the estimated EPS itself, in USD
        assert row.eps == scenario.eps
        assert len(row.cells) == 2
        for cell in row.cells:
            # EPS (USD) x 2 INR per USD x P/E
            assert cell.implied_price == round_two_places(row.eps * Decimal("2") * cell.pe)
    assert f"in the grid the EPS is converted at {RATE_WORDS}" in report.note
    assert "so the grid is in INR" in report.note


def test_the_grid_without_a_rate_stays_empty(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.multiples == []
    for row in report.grid:
        assert row.cells == []
    assert report.exchange_rate is None
    assert "the exchange rate between them is not available right now" in report.note


def test_the_grid_of_one_currency_is_not_converted(db_session, market, fake_rate):
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.currency == "INR"
    assert report.price_currency == "INR"
    assert report.exchange_rate is None
    assert "converted" not in report.note
    for row in report.grid:
        for cell in row.cells:
            assert cell.implied_price == round_two_places(row.eps * cell.pe)


def test_calculate_grid_leaves_the_eps_of_the_row_alone():
    scenario = valuation_service.Scenario(
        name="base",
        basis="test data",
        revenue_growth_pct=Decimal("10"),
        net_margin_pct=Decimal("10"),
        revenue=Decimal("1000"),
        net_income=Decimal("100"),
        eps=Decimal("5"),
    )
    multiples = [valuation_service.Multiple(label="own current P/E", pe=Decimal("12"))]

    grid = valuation_service.calculate_grid([scenario], multiples, Decimal("93.495"))

    assert grid[0].eps == Decimal("5")
    # 5 x 93.495 x 12
    assert grid[0].cells[0].implied_price == Decimal("5609.70")


# 8. The lines for the report writer: the rate is in the line, its source in the footnote
def test_the_pe_lines_of_the_report_show_the_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    by_item = {
        source.item: source for source in material[report_material_service.KEY_DATA] if source.item
    }
    pe = by_item["pe"]
    assert pe.text == (
        "P/E on the EPS of FY2026 (year ended 2026-03-31): 10.00 "
        "(EPS 50.00 USD, converted at 1 USD = 2 INR)"
    )
    assert pe.origin.endswith(". Exchange rate: Test data rate, rate of 2026-12-28 10:04 UTC")
    trailing = by_item["trailing_pe"]
    assert trailing.text == (
        "Trailing P/E on the EPS of the 12 months ended 2026-09-30: 12.50 "
        "(EPS 40.00 USD, converted at 1 USD = 2 INR)"
    )
    assert trailing.origin.endswith(". Exchange rate: Test data rate, rate of 2026-12-28 10:04 UTC")
    # and the note of the summary is a line too
    notes = [
        source.text
        for group in material.values()
        for source in group
        if source.text.startswith("Note: The financial statements")
    ]
    assert len(notes) == 1
    assert RATE_WORDS in notes[0]


def test_the_pe_lines_of_one_currency_are_as_before(db_session, market, fake_rate):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    by_item = {
        source.item: source for source in material[report_material_service.KEY_DATA] if source.item
    }
    assert by_item["pe"].text == "P/E on the EPS of FY2026 (year ended 2026-03-31): 20.00 (EPS 50.00)"
    assert "Exchange rate" not in by_item["pe"].origin
    assert "converted" not in by_item["trailing_pe"].text


def test_the_grid_lines_of_the_report_show_the_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_estimate_facts(material, report)

    grid_lines = [
        source
        for source in material[report_material_service.ESTIMATES]
        if "EPS multiplied by the" in source.text
    ]
    # three cases at two P/E values
    assert len(grid_lines) == 6
    for source in grid_lines:
        assert ", in INR after the EPS was converted at 1 USD = 2 INR: " in source.text
        assert source.origin.endswith(
            ". Exchange rate: Test data rate, rate of 2026-12-28 10:04 UTC"
        )
    first = grid_lines[0]
    assert first.text.startswith(
        "Estimate, bear case, EPS multiplied by the own current P/E of 10.00, in INR after"
    )
    # the EPS lines themselves are not converted and have the usual origin
    eps_lines = [
        source
        for source in material[report_material_service.ESTIMATES]
        if source.item == "eps"
    ]
    assert eps_lines != []
    for source in eps_lines:
        assert "Exchange rate" not in source.origin


def test_the_grid_lines_of_one_currency_are_as_before(db_session, market, fake_rate):
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_estimate_facts(material, report)

    for source in material[report_material_service.ESTIMATES]:
        assert "converted" not in source.text
        assert "Exchange rate" not in source.origin


# 9. The tables of the report
def test_the_key_data_table_has_a_row_for_the_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    table = report_service.key_data_table(summary)

    rows = {row[0]: row[1] for row in table.rows}
    assert rows["Currency of the share price"] == "INR"
    assert rows["Currency of the financial statements"] == "USD"
    assert rows["Exchange rate used for the P/E and the grid"] == RATE_WORDS
    assert rows["P/E on the EPS of FY2026 (year ended 2026-03-31)"] == "10.00"


def test_the_key_data_table_of_one_currency_has_no_rate_row(db_session, market, fake_rate):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    table = report_service.key_data_table(summary)

    assert "Exchange rate used for the P/E and the grid" not in [row[0] for row in table.rows]


def test_the_grid_table_names_the_currency_of_every_column(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    tables = report_service.all_estimate_tables(report)

    grid_table = [table for table in tables if table.title == "Estimate: valuation grid"][0]
    assert grid_table.columns == [
        "Case",
        "EPS (USD)",
        "EPS x own current P/E (10.00), in INR",
        "EPS x peer median P/E (20.00), in INR",
    ]
    assert RATE_WORDS in grid_table.note
    # the table of the three cases says its currency in the note
    cases_table = tables[0]
    assert "Revenue, net income and EPS are in USD." in cases_table.note


def test_the_grid_table_of_one_currency_is_as_before(db_session, market, fake_rate):
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    tables = report_service.all_estimate_tables(report)

    grid_table = [table for table in tables if table.title == "Estimate: valuation grid"][0]
    assert grid_table.columns == [
        "Case",
        "EPS",
        "EPS x own current P/E (20.00)",
        "EPS x peer median P/E (20.00)",
    ]


# 10. The text for the chat
def test_the_chat_summary_names_the_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"

    text = company_tools.format_summary(company_service.get_company_summary(db_session, "SAMPLE"))

    assert "P/E: 10.00 (EPS 50" in text
    assert f"Exchange rate used for the P/E and the trailing P/E: {RATE_WORDS}." in text
    assert "The EPS is in USD; it was converted to INR only for the P/E." in text


def test_the_chat_summary_of_one_currency_has_no_rate_line(db_session, market, fake_rate):
    text = company_tools.format_summary(company_service.get_company_summary(db_session, "SAMPLE"))

    assert "Exchange rate" not in text


def test_the_chat_estimates_name_the_rate(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    text = company_tools.format_estimates(report)

    assert f"The grid is in INR: the EPS (USD) was converted at {RATE_WORDS}" in text
    assert "Grid bear at own current P/E 10.00: EPS x P/E = " in text


# 11. The routes give the rate to the frontend
def test_the_summary_route_returns_the_rate(client, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert Decimal(body["valuation"]["pe"]) == Decimal("10.00")
    assert Decimal(body["valuation"]["eps"]) == Decimal("50")
    assert body["statement_currency"] == "USD"
    rate = body["exchange_rate"]
    assert rate["from_currency"] == "USD"
    assert rate["to_currency"] == "INR"
    assert Decimal(rate["rate"]) == Decimal("2")
    # the same moment, in whatever time zone the database writes it
    assert datetime.fromisoformat(rate["rate_time"]) == RATE_TIME
    assert rate["source"] == RATE_SOURCE


def test_the_summary_route_of_one_currency_has_no_rate(client, market, fake_rate):
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert body["exchange_rate"] is None
    assert Decimal(body["valuation"]["pe"]) == Decimal("20.00")


def test_the_estimates_route_returns_the_rate_and_the_grid_currency(client, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/estimates", headers=headers).json()

    assert body["currency"] == "USD"
    assert body["price_currency"] == "INR"
    assert Decimal(body["exchange_rate"]["rate"]) == Decimal("2")
    assert body["exchange_rate"]["source"] == RATE_SOURCE
    assert body["grid"][0]["cells"] != []


# 12. The rate as text
@pytest.mark.parametrize(
    "rate, text",
    [
        # as the database gives it back: ten digits after the point
        ("93.4950000000", "93.495"),
        ("100.0000000000", "100"),
        ("2.0000000000", "2"),
        # six significant digits, also for a small rate (1 JPY in USD) and a large one
        ("0.0106957590", "0.0106958"),
        ("7823.4567800000", "7823.46"),
        ("1.0676916000", "1.06769"),
    ],
)
def test_the_rate_is_written_with_six_digits_and_no_empty_zeros(rate, text):
    assert company_service.rate_number_text(Decimal(rate)) == text


def test_the_rate_texts():
    rate = RateUsed(
        from_currency="USD",
        to_currency="INR",
        rate=Decimal("93.4950000000"),
        rate_time=RATE_TIME,
        source="Yahoo Finance",
    )

    assert company_service.rate_pair_text(rate) == "1 USD = 93.495 INR"
    assert company_service.rate_origin_text(rate) == "Yahoo Finance, rate of 2026-12-28 10:04 UTC"
    assert company_service.rate_text(rate) == (
        "1 USD = 93.495 INR (Yahoo Finance, rate of 2026-12-28 10:04 UTC)"
    )


def test_the_rate_time_is_written_in_utc():
    # the same moment, given in Indian time (UTC + 5:30)
    india = timezone(timedelta(hours=5, minutes=30))
    rate = RateUsed(
        from_currency="USD",
        to_currency="INR",
        rate=Decimal("93.495"),
        rate_time=datetime(2026, 12, 28, 15, 34, tzinfo=india),
        source="Yahoo Finance",
    )

    assert company_service.rate_origin_text(rate) == "Yahoo Finance, rate of 2026-12-28 10:04 UTC"


def test_a_rate_without_a_time_names_only_its_source():
    rate = RateUsed(
        from_currency="GBP",
        to_currency="GBp",
        rate=Decimal("100"),
        rate_time=None,
        source="Definition of the currency unit",
    )

    assert company_service.rate_text(rate) == "1 GBP = 100 GBp (Definition of the currency unit)"


# 13. A label that is proven wrong is set aside. The real case: the market data said
#     "USD" for HCL Technologies and every number was in INR. Three things must hold
#     together: the two currencies are far apart in value, the P/E on the EPS as it
#     stands agrees with the P/E the market data states itself, and the revenue of the
#     statements is "rate" times the revenue of the last twelve months that the market
#     data states itself (that one is in the labelled currency).
#     In this sample data the revenue of the statements is 1210. The market data's own
#     revenue is 13: 1210 / 13 = 93.08, the rate of the tests (93).
#     Price 1000 / EPS 12.1 = 82.64, trailing 1000 / 9.68 = 103.31.
@pytest.fixture
def wrong_label(market):
    market["statement_currency"]["SAMPLE"] = "USD"
    market["eps"]["SAMPLE"] = Decimal("12.1")
    market["market_pe"]["SAMPLE"] = Decimal("100")
    market["trailing_revenue"]["SAMPLE"] = Decimal("13")
    return market


def test_a_label_proven_wrong_is_set_aside(db_session, wrong_label, rate_of_93):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # the statements are read in the currency of the share price: nothing is converted
    assert summary["statement_currency"] == "INR"
    assert summary["valuation"].pe == Decimal("82.64")
    assert summary["valuation"].trailing_pe == Decimal("103.31")
    assert summary["exchange_rate"] is None
    assert summary["no_conversion_reason"] is None
    # the reader is told what was concluded, from what, and by whom
    assert len(summary["warnings"]) == 1
    note = summary["warnings"][0]
    assert note.startswith(
        "The market data labels the financial statements of this company as USD, "
        "but its numbers fit INR, the currency of the share price"
    )
    assert "the revenue of the statements fits the market data's own revenue" in note
    assert "The statements are read as INR." in note
    assert "This is a conclusion of this app, not a statement of the market data." in note
    assert summary["financials"].notes == summary["warnings"]
    # what the market data said is still there, unchanged
    assert summary["company"].financial_currency == "USD"


def test_a_label_proven_wrong_gives_amounts_in_the_price_currency(
    db_session, wrong_label, rate_of_93
):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    text = company_tools.format_summary(summary)
    assert "Currency of the financial statements and the EPS: INR" in text
    # an INR amount is written in crore, not in million
    assert "revenue 0.00 crore" in text
    assert "Exchange rate" not in text

    material = report_material_service.build_material(summary)
    lines = [source.text for group in material.values() for source in group]
    assert lines[0].endswith("currency: INR")
    assert "P/E on the EPS of FY2026 (year ended 2026-03-31): 82.64 (EPS 12.10)" in lines
    assert [line for line in lines if line.startswith("Note: The market data labels")]


def test_a_label_proven_wrong_gives_a_grid_that_is_not_converted(
    db_session, wrong_label, rate_of_93
):
    organization_id = make_organization(db_session)

    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    assert report.currency == "INR"
    assert report.price_currency == "INR"
    assert report.exchange_rate is None
    assert "converted" not in report.note
    assert report.grid[0].cells != []
    for row in report.grid:
        for cell in row.cells:
            assert cell.implied_price == round_two_places(row.eps * cell.pe)


def test_a_peer_with_a_label_proven_wrong_counts_in_the_median(db_session, market, rate_of_93):
    market["statement_currency"]["USDCO"] = "USD"
    market["eps"]["USDCO"] = Decimal("12.1")
    market["market_pe"]["USDCO"] = Decimal("100")
    market["trailing_revenue"]["USDCO"] = Decimal("13")
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["USDCO"].pe == Decimal("82.64")
    assert by_ticker["USDCO"].warnings[0].startswith("The market data labels")
    # the median of 20 and 82.64
    assert comparison.median.pe == Decimal("51.32")


def test_with_a_label_proven_wrong_the_market_data_fills_an_uploaded_file(
    db_session, wrong_label, rate_of_93
):
    # with two real currencies the market statements are left out next to a file.
    # Here they are in the currency of the file after all, so they fill its gaps.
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
            FinancialValue("income", "revenue", FY26, Decimal("1210")),
            FinancialValue("income", "eps_basic", FY26, Decimal("12.5")),
        ],
    )
    db_session.commit()

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    # the EPS of the file, the net income of the market data
    assert summary["valuation"].pe == Decimal("80.00")
    assert summary["years"][0].net_income == Decimal("121")
    assert "net_income" in summary["financials"].filled_from_market
    assert summary["statement_currency"] == "INR"
    assert [note for note in summary["warnings"] if note.startswith("The market data labels")]


def test_currencies_of_similar_value_prove_nothing(db_session, wrong_label, fake_rate):
    # KNOWN LIMIT, written down as a test: at 2 for 1 the two readings are too close.
    # The label is not set aside, the EPS is converted, and the P/E of 51.65 passes
    # the check of 5b although the true one would be 103.31.
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["valuation"].trailing_pe == Decimal("51.65")
    assert summary["exchange_rate"].rate == Decimal("2")


def test_a_pe_that_does_not_agree_proves_nothing(db_session, wrong_label, rate_of_93):
    # 103.31 against 300: not the same P/E, so the label is only in doubt
    wrong_label["market_pe"]["SAMPLE"] = Decimal("300")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["valuation"].pe is None
    assert summary["no_conversion_reason"] == company_service.LABEL_IN_DOUBT


def test_without_a_pe_of_the_market_data_no_label_is_set_aside(
    db_session, wrong_label, rate_of_93
):
    wrong_label["market_pe"]["SAMPLE"] = None

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["no_conversion_reason"] == company_service.NO_YARDSTICK


def test_without_a_rate_no_label_is_set_aside(db_session, wrong_label):
    # the default of the tests: no rate. How far apart the currencies are is not known.
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["no_conversion_reason"] == company_service.NO_RATE


def test_a_revenue_that_does_not_fit_proves_nothing(db_session, wrong_label, rate_of_93):
    # the market data's own revenue is the revenue of the statements: one currency
    # for both, so the amounts are in the labelled currency. Only the EPS looks odd.
    wrong_label["trailing_revenue"]["SAMPLE"] = Decimal("1210")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["valuation"].pe is None
    assert summary["no_conversion_reason"] == company_service.LABEL_IN_DOUBT


def test_without_a_revenue_of_the_market_data_no_label_is_set_aside(
    db_session, wrong_label, rate_of_93
):
    wrong_label["trailing_revenue"]["SAMPLE"] = None

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["no_conversion_reason"] == company_service.LABEL_IN_DOUBT


#     How far apart must the currencies be? 5 times (LABEL_MIN_RATE). The real case
#     behind it: Vale trades in USD, is labelled BRL, and 1 BRL is about 0.18 USD.
def rate_is(monkeypatch, value: str) -> None:
    def fixed_rate(from_currency, to_currency):
        return ExchangeRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal(value),
            rate_time=RATE_TIME,
            source=RATE_SOURCE,
        )

    monkeypatch.setattr(market_data_client, "get_exchange_rate", fixed_rate)


@pytest.mark.parametrize(
    "rate, trailing_revenue, set_aside",
    [
        # 6 for 1 and 1 for 6: far enough apart
        ("6", "201.67", True),
        ("0.1667", "7260", True),
        # 4 for 1 and 1 for 4: too close, nothing is concluded
        ("4", "302.5", False),
        ("0.25", "4840", False),
    ],
)
def test_how_far_apart_the_currencies_must_be(
    db_session, wrong_label, monkeypatch, rate, trailing_revenue, set_aside
):
    # the market data's own revenue is chosen so that proof 3 holds at every rate
    rate_is(monkeypatch, rate)
    wrong_label["trailing_revenue"]["SAMPLE"] = Decimal(trailing_revenue)

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    if set_aside:
        assert summary["statement_currency"] == "INR"
        assert summary["exchange_rate"] is None
    else:
        assert summary["statement_currency"] == "USD"


#     The annual report reader asks the same question before it pays for a page
def test_statements_in_other_currency(db_session, market, rate_of_93):
    market["statement_currency"]["USDCO"] = "USD"
    # labelled USD, proven to be INR
    market["statement_currency"]["WRONG"] = "USD"
    market["eps"]["WRONG"] = Decimal("12.1")
    market["market_pe"]["WRONG"] = Decimal("100")
    market["trailing_revenue"]["WRONG"] = Decimal("13")

    def answer(ticker):
        company = company_service.get_company(db_session, ticker)
        return company_service.statements_in_other_currency(db_session, company)

    assert answer("SAMPLE") is False
    assert answer("USDCO") is True
    assert answer("WRONG") is False


def test_a_right_label_is_never_set_aside(db_session, market, rate_of_93):
    # really in USD: the P/E on the EPS as it stands is 1000 / 0.4 = 2500, far from 21
    market["statement_currency"]["SAMPLE"] = "USD"
    market["eps"]["SAMPLE"] = Decimal("0.5")
    market["market_pe"]["SAMPLE"] = Decimal("21")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["statement_currency"] == "USD"
    assert summary["exchange_rate"].rate == Decimal("93")


class SampleRecord:
    def __init__(self, item, value, period_end=FY26):
        self.item = item
        self.value = Decimal(value)
        self.period_end = period_end


class SampleCompany:
    def __init__(self, rate, trailing_revenue):
        self.exchange_rate = None if rate is None else Decimal(rate)
        self.market_trailing_revenue = None if trailing_revenue is None else Decimal(trailing_revenue)


@pytest.mark.parametrize(
    "revenue, trailing_revenue, rate, fits",
    [
        # the four real cases (millions). The statements are in the price currency:
        # HCL Technologies, labelled USD, priced in INR
        ("1301440", "14849", "93.65", True),
        # Vale, labelled BRL, priced in USD
        ("38400", "215730", "0.1761", True),
        # Petrobras, labelled BRL, priced in USD. Its share is a bundle of two ordinary
        # shares: the number of shares plays no part in this proof.
        ("89190", "590660", "0.1761", True),
        # real cases with a right label: both revenues are in the labelled currency
        # Infosys, USD and INR
        ("20158", "20370", "93.65", False),
        # TSMC, TWD and USD: the last twelve months are a quarter above the last year
        ("3809050", "4946800", "0.0303", False),
        # the edges of the 40% limit around a rate of 10
        ("1390", "100", "10", True),
        ("1410", "100", "10", False),
        ("610", "100", "10", True),
        ("590", "100", "10", False),
        # nothing to compare with
        ("1000", None, "10", False),
        ("1000", "100", None, False),
        # a loss-making shell with no sales proves nothing
        ("0", "100", "10", False),
    ],
)
def test_revenue_fits_price_currency(revenue, trailing_revenue, rate, fits):
    company = SampleCompany(rate, trailing_revenue)
    records = [SampleRecord("revenue", revenue)]

    assert company_service.revenue_fits_price_currency(company, records) is fits


def test_revenue_proof_uses_the_newest_year_with_a_revenue():
    company = SampleCompany("10", "100")
    # a bank has no revenue line at all: nothing is proven
    assert company_service.revenue_fits_price_currency(company, []) is False
    assert company_service.revenue_fits_price_currency(
        company, [SampleRecord("net_income", "1000")]
    ) is False
    # the newest year counts, not an older one that would fit
    records = [SampleRecord("revenue", "5000", FY26), SampleRecord("revenue", "1000", FY25)]
    assert company_service.revenue_fits_price_currency(company, records) is False


# 14. A share priced in a hundredth of a currency (London: pence). Price times shares
#     is a market cap in pence; it is shown in pounds. No exchange rate is needed.
@pytest.fixture
def london(market, monkeypatch):
    # the real client function: pounds and pence never call Yahoo
    monkeypatch.setattr(market_data_client, "get_exchange_rate", real_get_exchange_rate)
    market["price_currency"]["SAMPLE"] = "GBp"
    market["statement_currency"]["SAMPLE"] = "GBP"
    market["eps"]["SAMPLE"] = Decimal("0.5")
    return market


def test_a_market_cap_in_pence_is_shown_in_pounds(db_session, london):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    valuation = summary["valuation"]
    # 1000 pence x 10 shares = 10,000 pence = 100 pounds
    assert valuation.market_cap == Decimal("100.00")
    assert valuation.market_cap_currency == "GBP"
    # the share price itself stays in pence, as the exchange quotes it
    assert summary["company"].price == Decimal("1000")
    assert summary["company"].currency == "GBp"


def test_the_market_cap_of_every_other_share_is_untouched(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].market_cap == Decimal("10000.00")
    assert summary["valuation"].market_cap_currency == "INR"


def test_the_report_names_all_three_currencies_of_a_london_share(db_session, london):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)
    lines = [source.text for group in material.values() for source in group]
    assert lines[0].endswith(
        "currency of the share price: GBp, currency of the market cap: GBP, "
        "currency of the financial statements: GBP"
    )
    # three currencies in one report: every amount names its own
    assert "Market cap: 0.00 million GBP" in lines
    assert "52 week high: 1,200.00 GBp" in lines

    rows = {row[0]: row[1] for row in report_service.key_data_table(summary).rows}
    assert rows["Currency of the share price"] == "GBp"
    assert rows["Currency of the market cap"] == "GBP"
    assert rows["Currency of the financial statements"] == "GBP"


def test_the_key_data_table_has_no_market_cap_currency_row_for_other_shares(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    labels = [row[0] for row in report_service.key_data_table(summary).rows]
    assert "Currency of the market cap" not in labels


def test_the_chat_names_the_currency_of_a_london_market_cap(db_session, london):
    text = company_tools.format_summary(company_service.get_company_summary(db_session, "SAMPLE"))

    assert "Currency of the share price: GBp. Currency of the market cap: GBP" in text
    assert "Currency of the share price and the market cap" not in text


def test_a_peer_priced_in_pence_has_its_market_cap_in_pounds(db_session, market, monkeypatch):
    monkeypatch.setattr(market_data_client, "get_exchange_rate", real_get_exchange_rate)
    market["price_currency"]["USDCO"] = "GBp"
    market["statement_currency"]["USDCO"] = "GBP"
    market["eps"]["USDCO"] = Decimal("0.5")
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["USDCO"].market_cap == Decimal("100.00")
    assert by_ticker["USDCO"].currency == "GBP"
    assert by_ticker["ONE"].currency == "INR"


def test_the_summary_route_returns_the_currency_of_the_market_cap(client, london):
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert Decimal(body["valuation"]["market_cap"]) == Decimal("100.00")
    assert body["valuation"]["market_cap_currency"] == "GBP"
    assert body["company"]["currency"] == "GBp"


@pytest.mark.parametrize(
    "currency, main",
    [("GBp", "GBP"), ("GBX", "GBP"), ("ZAc", "ZAR"), ("ILA", "ILS"), ("INR", "INR"), (None, None)],
)
def test_main_currency(currency, main):
    assert company_service.main_currency(currency) == main


def test_in_main_currency():
    assert company_service.in_main_currency(Decimal("10000"), "GBp") == Decimal("100.00")
    assert company_service.in_main_currency(Decimal("10000"), "INR") == Decimal("10000")
    assert company_service.in_main_currency(None, "GBp") is None


# 15. Two currencies in one report: every money amount and every price names its
#     currency. A real report of Infosys read "market cap is 439,213.07 crore" and one
#     sentence later "revenue was 20,158.00 million": rupees and dollars, and the text
#     did not say which is which.
def test_show_names_the_currency_only_when_asked():
    show = report_material_service.show

    assert show(Decimal("20158000000"), "money", "USD") == "20,158.00 million"
    assert show(Decimal("20158000000"), "money", "USD", named=True) == "20,158.00 million USD"
    assert show(Decimal("1084"), "price", "INR", named=True) == "1,084.00 INR"
    # a percentage, a ratio and a number of days have no currency
    assert show(Decimal("16.44"), "percent", "USD", named=True) == "16.44%"
    assert show(Decimal("14.30"), "ratio", "USD", named=True) == "14.30"
    assert show(Decimal("48"), "days", "USD", named=True) == "48 days"
    # no currency known: nothing is added
    assert show(Decimal("1084"), "price", None, named=True) == "1,084.00"


def test_the_lines_of_a_company_with_two_currencies_name_the_currency(
    db_session, market, fake_rate
):
    market["statement_currency"]["SAMPLE"] = "USD"
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    lines = [source.text for group in material.values() for source in group]
    # the share price, the range and the market cap in INR
    assert "52 week high: 1,200.00 INR" in lines
    assert "52 week low: 800.00 INR" in lines
    assert "Market cap: 0.00 crore INR" in lines
    # the statement amounts in USD
    assert "Revenue, FY2026 (year ended 2026-03-31): 0.00 million USD" in lines
    assert "Net income, FY2026 (year ended 2026-03-31): 0.00 million USD" in lines
    # a percentage stays as it is
    assert "Net margin, FY2026 (year ended 2026-03-31): 10.00%" in lines


def test_the_lines_of_a_company_with_one_currency_are_as_before(db_session, market, fake_rate):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    lines = [source.text for group in material.values() for source in group]
    assert "52 week high: 1,200.00" in lines
    assert "Market cap: 0.00 crore" in lines
    assert "Revenue, FY2026 (year ended 2026-03-31): 0.00 crore" in lines


def test_the_estimate_lines_of_two_currencies_name_the_currency(db_session, market, fake_rate):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_estimate_facts(material, report)

    by_item = {}
    for source in material[report_material_service.ESTIMATES]:
        if source.text.startswith("Estimate, base case"):
            by_item[source.item] = source.text
    assert by_item["revenue"].endswith(" million USD")
    assert by_item["net_income"].endswith(" million USD")
    assert by_item["eps"].endswith(" USD")
    # an assumption is a percentage
    assert by_item["net_margin_pct"].endswith("%")


def test_the_estimate_lines_of_one_currency_are_as_before(db_session, market, fake_rate):
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_estimate_facts(material, report)

    for source in material[report_material_service.ESTIMATES]:
        assert not source.text.endswith(" INR")
        assert not source.text.endswith(" USD")


def test_the_estimate_lines_name_the_currency_also_without_a_grid(db_session, market):
    # two currencies and no rate: there is no grid, but revenue and EPS are still in USD
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_estimate_facts(material, report)

    eps_lines = [
        source.text
        for source in material[report_material_service.ESTIMATES]
        if source.item == "eps"
    ]
    assert eps_lines != []
    for line in eps_lines:
        assert line.endswith(" USD")


# 16. The peer table. The market caps are not converted into one currency: when the
#     rows are in different currencies, every market cap names its own. And the P/E of
#     a row with a converted EPS names the rate in its footnote.
def test_market_caps_in_different_currencies_name_their_currency(db_session, market, monkeypatch):
    monkeypatch.setattr(market_data_client, "get_exchange_rate", real_get_exchange_rate)
    market["price_currency"]["USDCO"] = "GBp"
    market["statement_currency"]["USDCO"] = "GBP"
    market["eps"]["USDCO"] = Decimal("0.5")
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_peer_facts(material, comparison)

    caps = [
        source.text
        for source in material[report_material_service.PEERS]
        if source.text.startswith("Market cap")
    ]
    assert len(caps) == 3
    assert caps[0].endswith("0.00 crore INR")
    assert [line for line in caps if "USDCO" in line][0].endswith("0.00 million GBP")

    # the same in the table of the report
    table = report_service.peer_table(comparison)
    cap_column = table.columns.index("Market cap")
    cells = {row[0]: row[cap_column] for row in table.rows}
    assert cells["SAMPLE Company (test data) (SAMPLE)"] == "0.00 crore INR"
    assert cells["USDCO Company (test data) (USDCO)"] == "0.00 million GBP"


def test_market_caps_in_one_currency_are_as_before(db_session, market, fake_rate):
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_peer_facts(material, comparison)

    caps = [
        source.text
        for source in material[report_material_service.PEERS]
        if source.text.startswith("Market cap")
    ]
    assert len(caps) == 3
    for line in caps:
        assert line.endswith("0.00 crore")
    table = report_service.peer_table(comparison)
    cap_column = table.columns.index("Market cap")
    for row in table.rows[:-1]:
        assert row[cap_column] == "0.00 crore"


def test_the_pe_of_a_converted_peer_names_the_rate_in_its_footnote(db_session, market, fake_rate):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_peer_facts(material, comparison)

    pe_lines = {
        source.who: source
        for source in material[report_material_service.PEERS]
        if source.item == "pe" and source.text.startswith("P/E, ")
    }
    converted = pe_lines["USDCO Company (test data)"]
    assert converted.text.endswith(": 10.00")
    assert converted.origin.endswith(
        ". Exchange rate: Test data rate, rate of 2026-12-28 10:04 UTC"
    )
    # a row with one currency, and the other lines of the converted row, name no rate
    assert "Exchange rate" not in pe_lines["ONE Company (test data)"].origin
    for source in material[report_material_service.PEERS]:
        if source.item != "pe":
            assert "Exchange rate" not in source.origin


def test_the_company_row_of_a_converted_company_names_the_rate_too(db_session, market, fake_rate):
    # the real case: the text of the Infosys report took its P/E from the peer table,
    # and that footnote did not name the rate
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    material = {}
    report_material_service.add_peer_facts(material, comparison)

    own_pe = [
        source
        for source in material[report_material_service.PEERS]
        if source.item == "pe" and source.who == "" and source.text.startswith("P/E, SAMPLE")
    ]
    assert len(own_pe) == 1
    assert own_pe[0].origin.endswith(
        ". Exchange rate: Test data rate, rate of 2026-12-28 10:04 UTC"
    )


# 17. A second real report of Infosys showed what was still missing: its own market cap
#     in the peer text read "437,187.74 crore" next to a revenue of "20,158.00 million
#     USD". The peers were all priced in INR, so nothing was named. In a report that
#     holds two currencies the peer lines, the comparison lines, the order lines, the
#     change lines and the peer table now name the currency too.
def test_peer_lines_name_the_currency_in_a_report_with_two_currencies(
    db_session, market, fake_rate
):
    # SAMPLE reports in USD; every row of the peer table is priced in INR
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    summary = company_service.get_company_summary(db_session, "SAMPLE", organization_id)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)
    assert {row.currency for row in [comparison.company] + comparison.peers} == {"INR"}

    material = report_material_service.build_material(summary, comparison)

    peers = [source.text for source in material[report_material_service.PEERS]]
    caps = [line for line in peers if line.startswith("Market cap, ")]
    assert len(caps) == 3
    for line in caps:
        assert line.endswith(" crore INR")
    compared = [line for line in peers if line.startswith("Comparison: Market cap of")]
    assert compared != []
    for line in compared:
        assert line.count(" crore INR") == 2
    order = [line for line in peers if line.startswith("Order by Market cap")]
    assert order[0].count(" crore INR") == 3
    # a ratio never gets a currency
    for line in peers:
        if line.startswith(("P/E, ", "ROE, ", "Comparison: P/E", "Order by P/E")):
            assert not line.endswith((" INR", " USD")), line


def test_change_lines_name_the_currency_in_a_report_with_two_currencies(
    db_session, market, fake_rate
):
    market["statement_currency"]["SAMPLE"] = "USD"
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    material = report_material_service.build_material(summary)

    lines = [source.text for group in material.values() for source in group]
    # "Change: Revenue rose from ...", not the line of the revenue growth
    changes = [line for line in lines if line.startswith("Change: Revenue rose")]
    assert changes != []
    for line in changes:
        assert line.count(" million USD") == 2
    # a percentage in a change line stays as it is
    for line in lines:
        if line.startswith("Change: Net margin"):
            assert "USD" not in line


def test_peer_and_change_lines_of_one_currency_are_as_before(db_session, market, fake_rate):
    organization_id = make_organization(db_session)
    summary = company_service.get_company_summary(db_session, "SAMPLE", organization_id)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    material = report_material_service.build_material(summary, comparison)

    for group in material.values():
        for source in group:
            if source.text.startswith(("Market cap, ", "Comparison: ", "Order by ", "Change: ")):
                assert " INR" not in source.text, source.text


def test_peer_table_names_the_currency_in_a_report_with_two_currencies(
    db_session, market, fake_rate
):
    market["statement_currency"]["SAMPLE"] = "USD"
    organization_id = make_organization(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    named = report_service.peer_table(comparison, two_currencies=True)
    plain = report_service.peer_table(comparison)

    position = named.columns.index("Market cap")
    for row in named.rows[:3]:
        assert row[position].endswith(" crore INR")
    for row in plain.rows[:3]:
        assert row[position].endswith(" crore")

