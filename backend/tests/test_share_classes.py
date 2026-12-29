# Tests for the share count of a company with more than one class of shares.
# Written after a free scan of real market data showed that it holds two share counts:
# one for the class of shares behind the ticker, and one for the whole company. For
# Alphabet the first is 5.9 billion shares and the second 12.3 billion. Price x the
# first count gave a market cap of 48% of the real one, and the estimated EPS came out
# at about double.
# Now the count of the whole company is used, a note names both counts, and a warning
# is added when the statements themselves divide the profit by quite another number.
# Nothing here calls Yahoo: the market data is FAKE sample data.

# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import (
    CompanyProfile,
    ExchangeRate,
    FinancialValue,
    PeerList,
    PeerMatch,
)
from app.models.organization import Organization
from app.repositories import company_repository
from app.services import company_service, peer_service, valuation_service
from tests.test_chat import login_as

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)

# four quarters that follow each other, newest first
QUARTERS = [date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31), date(2025, 12, 31)]


# 2. FAKE market data (tests only). Every company has a price of 1000 and, when a test
#    says nothing, 10 shares of the class behind its ticker and no second count.
#    "setup" says, per ticker: the count of the whole company ("whole"), the count of
#    the one class ("one_class"), the count in the balance sheet ("sheet_shares"), the
#    currency of the share price and of the statements, the EPS of the newest year, and
#    whether the quarters hold an EPS or only a profit.
#    The profit of the newest year is 250. A company of 25 shares divides it by 25:
#    that is the EPS of 10 a test gets when it says nothing.
@pytest.fixture
def market(monkeypatch):
    setup = {
        "whole": {},
        "one_class": {},
        "sheet_shares": {},
        "price_currency": {},
        "statement_currency": {},
        "eps": {},
        "market_pe": {},
        "trailing_revenue": {},
        "quarterly_profit": {},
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
            shares_outstanding=setup["one_class"].get(ticker, 10),
            week52_high=Decimal("1200"),
            week52_low=Decimal("800"),
            source="Test data",
            fetched_at=datetime.now(timezone.utc),
            financial_currency=setup["statement_currency"].get(ticker, price_currency),
            market_trailing_pe=setup["market_pe"].get(ticker),
            market_trailing_revenue=setup["trailing_revenue"].get(ticker),
            shares_all_classes=setup["whole"].get(ticker),
        )

    def fake_values(ticker):
        values = [
            FinancialValue("income", "revenue", FY26, Decimal("2500")),
            FinancialValue("income", "net_income", FY26, Decimal("250")),
            FinancialValue("income", "eps_basic", FY26, setup["eps"].get(ticker, Decimal("10"))),
            FinancialValue("balance", "total_equity", FY26, Decimal("1000")),
            FinancialValue("income", "revenue", FY25, Decimal("2200")),
            FinancialValue("income", "net_income", FY25, Decimal("220")),
            FinancialValue("income", "revenue", FY24, Decimal("2000")),
            FinancialValue("income", "net_income", FY24, Decimal("100")),
        ]
        if ticker in setup["sheet_shares"]:
            values.append(
                FinancialValue("balance", "shares", FY26, setup["sheet_shares"][ticker])
            )
        # only a profit for every quarter, no EPS: the trailing EPS is then
        # the profit of four quarters / the share count
        if ticker in setup["quarterly_profit"]:
            for quarter_end in QUARTERS:
                values.append(
                    FinancialValue(
                        "quarter", "quarterly_net_income", quarter_end,
                        setup["quarterly_profit"][ticker],
                    )
                )
        return values

    def fake_find_peers(ticker):
        peers = [
            PeerMatch(ticker="ONE", name="ONE", market_cap=Decimal("9000")),
            PeerMatch(ticker="TWO", name="TWO", market_cap=Decimal("9000")),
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


#    A company as the two helper functions need it: only the two counts
def company_with(whole, one_class):
    return SimpleNamespace(shares_all_classes=whole, shares_outstanding=one_class)


#    One number of a statement, as the check reads it
def number(item: str, period_end: date, value: str):
    return SimpleNamespace(item=item, period_end=period_end, value=Decimal(value))


# 3. The profile reads both counts from the market data, and both are saved
def test_the_profile_reads_both_share_counts(monkeypatch):
    class FakeTicker:
        def __init__(self, ticker):
            self.info = {
                "longName": "Sample Holdings Inc.",
                "currency": "USD",
                "sharesOutstanding": 5888,
                "impliedSharesOutstanding": 12294,
            }

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)

    profile = market_data_client.get_company_profile("sample")

    assert profile.shares_outstanding == 5888
    assert profile.shares_all_classes == 12294


def test_a_profile_without_the_second_count_has_none(monkeypatch):
    class FakeTicker:
        def __init__(self, ticker):
            self.info = {"longName": "Sample Limited", "sharesOutstanding": 5888}

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)

    profile = market_data_client.get_company_profile("sample")

    assert profile.shares_outstanding == 5888
    assert profile.shares_all_classes is None


def test_both_counts_are_saved_with_the_company(db_session, market):
    market["whole"]["SAMPLE"] = 25

    company_service.get_company(db_session, "SAMPLE")

    saved = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    assert saved.shares_outstanding == 10
    assert saved.shares_all_classes == 25


# 4. Which count is used: the whole company first, the one class as the fallback
@pytest.mark.parametrize(
    "whole, one_class, expected",
    [
        (25, 10, 25),
        (25, None, 25),
        (None, 10, 10),
        # a count of zero is no count
        (0, 10, 10),
        (None, None, None),
    ],
)
def test_the_count_of_the_whole_company_comes_first(whole, one_class, expected):
    assert company_service.share_count(company_with(whole, one_class)) == expected


# 5. The note that names both counts, only when they differ by more than 1%
@pytest.mark.parametrize(
    "whole, one_class",
    [
        (10, 10),
        # Shell: 5,598 against 5,594 million shares, a difference of 0.07%
        (5598, 5594),
        # exactly 1% apart is still "the same"
        (1010, 1000),
        # one of the two is missing: nothing can be said
        (None, 10),
        (25, None),
        (0, 10),
    ],
)
def test_no_note_when_the_two_counts_are_the_same(whole, one_class):
    assert company_service.share_classes_note(company_with(whole, one_class)) is None


def test_the_note_names_both_counts_and_the_one_that_is_used():
    note = company_service.share_classes_note(company_with(12294000000, 5888000000))

    assert note == (
        "The market data counts 12,294,000,000 shares for the whole company (every class "
        "of shares, in shares of this ticker) and 5,888,000,000 for the class behind this "
        "ticker alone. Market cap and the estimated EPS use the count for the whole company."
    )


def test_a_little_more_than_one_percent_apart_gets_the_note():
    assert company_service.share_classes_note(company_with(1011, 1000)) is not None


# 6. The summary: market cap on the count of the whole company
def test_the_market_cap_counts_every_class_of_shares(db_session, market):
    market["whole"]["SAMPLE"] = 25

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # 1000 x 25 shares, not 1000 x the 10 shares of the one class
    assert summary["valuation"].market_cap == Decimal("25000.00")
    assert summary["shares"] == 25
    # the reader is told, in a note; it is no warning about the data
    assert summary["financials"].notes == [
        company_service.share_classes_note(company_with(25, 10))
    ]
    assert summary["warnings"] == []


def test_a_company_with_one_class_of_shares_is_untouched(db_session, market):
    market["whole"]["SAMPLE"] = 10

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].market_cap == Decimal("10000.00")
    assert summary["shares"] == 10
    assert summary["financials"].notes == []


def test_without_the_second_count_the_one_class_is_used(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["valuation"].market_cap == Decimal("10000.00")
    assert summary["shares"] == 10
    assert summary["financials"].notes == []


def test_without_any_live_count_the_balance_sheet_count_is_used(db_session, market):
    market["one_class"]["SAMPLE"] = None
    market["sheet_shares"]["SAMPLE"] = Decimal("30")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["shares"] == 30
    assert summary["valuation"].market_cap == Decimal("30000.00")


def test_the_whole_count_comes_before_the_balance_sheet_count(db_session, market):
    # an ADR: the balance sheet counts local shares, five for every share of this ticker
    market["whole"]["SAMPLE"] = 25
    market["sheet_shares"]["SAMPLE"] = Decimal("125")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["shares"] == 25
    assert summary["valuation"].market_cap == Decimal("25000.00")


def test_a_price_in_pence_gives_the_whole_market_cap_in_pounds(db_session, market):
    # Rio Tinto: listed in London and in Sydney, the price in London is in pence
    market["price_currency"]["SAMPLE"] = "GBp"
    market["whole"]["SAMPLE"] = 25

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # 1000 pence x 25 shares = 25,000 pence = 250 pounds
    assert summary["valuation"].market_cap == Decimal("250.00")
    assert summary["valuation"].market_cap_currency == "GBP"


# 7. The estimated EPS is the estimated profit / the count of the whole company
def test_the_estimated_eps_counts_every_class_of_shares(db_session, market):
    # WHOLE: 10 shares in its class, 25 in the whole company
    market["whole"]["WHOLE"] = 25
    # PLAIN: one class of 25 shares, and the same statements
    market["one_class"]["PLAIN"] = 25
    organization_id = make_organization(db_session)

    whole = valuation_service.get_estimate_report(db_session, "WHOLE", organization_id)
    plain = valuation_service.get_estimate_report(db_session, "PLAIN", organization_id)

    whole_eps = [scenario.eps for scenario in whole.estimates.scenarios]
    plain_eps = [scenario.eps for scenario in plain.estimates.scenarios]
    assert len(whole_eps) == 3
    assert None not in whole_eps
    assert whole_eps == plain_eps


def test_the_estimated_eps_on_one_class_would_be_too_high(db_session, market):
    # the same company twice, once without the count of the whole company
    market["whole"]["WHOLE"] = 25
    organization_id = make_organization(db_session)

    whole = valuation_service.get_estimate_report(db_session, "WHOLE", organization_id)
    one_class = valuation_service.get_estimate_report(db_session, "CLASS", organization_id)

    for scenario, other in zip(whole.estimates.scenarios, one_class.estimates.scenarios):
        # the same profit, divided by 25 shares and by 10 shares
        assert scenario.net_income == other.net_income
        assert scenario.eps < other.eps
        assert abs(other.eps / scenario.eps - Decimal("2.5")) < Decimal("0.01")


# 8. The warning. The statements divide the profit by a share count of their own:
#    net income / EPS. When the count of the whole company is more than 25% away from
#    it, the market data does not agree with itself, and the reader is told.
#    The real case: for Fox the market data counts 568 million shares, and net income /
#    EPS gives 431 million.
def test_no_warning_when_the_statements_fit_the_count(db_session, market):
    # profit 250 / EPS 10 = 25 shares, the count of the whole company
    market["whole"]["SAMPLE"] = 25

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["warnings"] == []


def test_a_count_that_does_not_fit_the_statements_gets_a_warning(db_session, market):
    # profit 250 / EPS 5 = 50 shares, the market data counts 25
    market["whole"]["SAMPLE"] = 25
    market["eps"]["SAMPLE"] = Decimal("5")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert summary["warnings"] == [
        "The market data counts 25 shares for the whole company, but its statements "
        "divide the profit by another number: net income / EPS of the year ended "
        "2026-03-31 gives 50 shares. Market cap and the estimated EPS are counted on the "
        "first number and may be off."
    ]
    # the note about the two counts comes first, the warning after it
    assert len(summary["financials"].notes) == 2
    assert summary["financials"].notes[1] == summary["warnings"][0]
    # the numbers are still shown: we cannot say which of the two is wrong
    assert summary["valuation"].market_cap == Decimal("25000.00")


@pytest.mark.parametrize(
    "eps, warned",
    [
        # 250 / 8 = 31.25 shares: 25 is 20% below it
        ("8", False),
        # 250 / 12.5 = 20 shares: 25 is exactly 25% above it, still inside
        ("12.5", False),
        # 250 / 13 = 19.23 shares: 25 is 30% above it
        ("13", True),
        # 250 / 7 = 35.71 shares: 25 is 30% below it
        ("7", True),
    ],
)
def test_the_warning_starts_beyond_a_quarter(eps, warned):
    company = company_with(25, 10)
    records = [number("net_income", FY26, "250"), number("eps_basic", FY26, eps)]

    warning = company_service.share_count_warning(company, records)

    assert (warning is not None) == warned


def test_one_class_of_shares_is_never_checked():
    # no count was chosen over another, so there is nothing to warn about
    records = [number("net_income", FY26, "250"), number("eps_basic", FY26, "5")]

    assert company_service.share_count_warning(company_with(10, 10), records) is None
    assert company_service.share_count_warning(company_with(None, 10), records) is None


def test_the_profit_and_the_eps_must_be_of_the_same_year():
    # the real case of HEICO: the newest year had an EPS and no profit yet. The profit
    # of the year before / the EPS of the newest year would be a wrong share count.
    company = company_with(25, 10)
    records = [
        number("eps_basic", FY26, "20"),
        number("net_income", FY25, "250"),
        number("eps_basic", FY25, "10"),
    ]

    # checked on FY2025, where both numbers stand: 250 / 10 = 25 shares
    assert company_service.share_count_warning(company, records) is None


def test_a_year_with_one_of_the_two_numbers_is_skipped_not_the_end():
    # FY2026 has an EPS only, so the check goes on to FY2025: 250 / 5 = 50 shares
    company = company_with(25, 10)
    records = [
        number("eps_basic", FY26, "20"),
        number("net_income", FY25, "250"),
        number("eps_basic", FY25, "5"),
    ]

    warning = company_service.share_count_warning(company, records)

    assert "year ended 2025-03-31 gives 50 shares" in warning


def test_the_newest_year_with_both_numbers_is_the_one_checked():
    company = company_with(25, 10)
    records = [
        number("net_income", FY26, "250"),
        number("eps_basic", FY26, "5"),
        number("net_income", FY25, "250"),
        number("eps_basic", FY25, "10"),
    ]

    warning = company_service.share_count_warning(company, records)

    assert "year ended 2026-03-31 gives 50 shares" in warning


def test_an_eps_printed_too_roughly_is_not_divided_by():
    # 0.04 may stand for 0.035 or 0.045: the share count from it would be a guess
    company = company_with(25, 10)
    records = [number("net_income", FY26, "250"), number("eps_basic", FY26, "0.04")]

    assert company_service.share_count_warning(company, records) is None


def test_a_loss_is_checked_like_a_profit():
    company = company_with(25, 10)
    fits = [number("net_income", FY26, "-250"), number("eps_basic", FY26, "-10")]
    apart = [number("net_income", FY26, "-250"), number("eps_basic", FY26, "-5")]

    assert company_service.share_count_warning(company, fits) is None
    assert "gives 50 shares" in company_service.share_count_warning(company, apart)


def test_a_profit_with_a_negative_eps_gives_no_count():
    company = company_with(25, 10)
    records = [number("net_income", FY26, "250"), number("eps_basic", FY26, "-5")]

    assert company_service.share_count_warning(company, records) is None


def test_no_year_with_both_numbers_gives_no_warning():
    company = company_with(25, 10)
    records = [number("net_income", FY26, "250"), number("eps_basic", FY25, "5")]

    assert company_service.share_count_warning(company, records) is None
    assert company_service.share_count_warning(company, []) is None


# 9. The peer table
def test_a_peer_with_several_classes_gets_its_whole_market_cap(db_session, market):
    market["whole"]["ONE"] = 25
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert by_ticker["ONE"].market_cap == Decimal("25000.00")
    assert by_ticker["TWO"].market_cap == Decimal("10000.00")
    # the note about the two counts belongs to the company's own summary, not to a row
    assert by_ticker["ONE"].warnings == []


def test_a_peer_whose_count_does_not_fit_shows_the_warning(db_session, market):
    market["whole"]["ONE"] = 25
    market["eps"]["ONE"] = Decimal("5")
    organization_id = make_organization(db_session)

    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    by_ticker = {row.ticker: row for row in comparison.peers}
    assert len(by_ticker["ONE"].warnings) == 1
    assert "divide the profit by another number" in by_ticker["ONE"].warnings[0]
    assert by_ticker["TWO"].warnings == []


# 10. The route gives both counts and the note to the frontend
def test_the_summary_route_returns_both_counts(client, market):
    market["whole"]["SAMPLE"] = 25
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert body["company"]["shares_outstanding"] == 10
    assert body["company"]["shares_all_classes"] == 25
    assert Decimal(body["valuation"]["market_cap"]) == Decimal("25000.00")
    assert "25 shares for the whole company" in body["financials"]["notes"][0]


def test_the_summary_route_of_one_class_has_no_second_count(client, market):
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert body["company"]["shares_all_classes"] is None
    assert body["financials"]["notes"] == []


# 11. The proof of a wrong currency label (company_service 5d) uses the same count.
#     Its second point compares our P/E with the P/E the market data states itself.
#     Without an EPS for the quarters, our P/E is price / (profit of four quarters /
#     share count): on the 10 shares of one class it is 40, on the 25 shares of the
#     whole company it is 100, which is what the market data states.
def test_the_label_proof_counts_every_class_of_shares(db_session, market, monkeypatch):
    def ninety_three_for_one(from_currency, to_currency):
        return ExchangeRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal("93"),
            rate_time=datetime(2026, 12, 28, 10, 4, tzinfo=timezone.utc),
            source="Test data rate",
        )

    monkeypatch.setattr(market_data_client, "get_exchange_rate", ninety_three_for_one)
    market["whole"]["SAMPLE"] = 25
    # labelled USD, but every number is in INR, the currency of the share price
    market["statement_currency"]["SAMPLE"] = "USD"
    market["market_pe"]["SAMPLE"] = Decimal("100")
    # the revenue of the statements is 2500: 2500 / 26.88 = 93, the rate
    market["trailing_revenue"]["SAMPLE"] = Decimal("26.88")
    # four quarters of 62.5 = a profit of 250 in the last twelve months
    market["quarterly_profit"]["SAMPLE"] = Decimal("62.5")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # the label was set aside: the statements are read in the price currency
    assert summary["statement_currency"] == "INR"
    assert summary["valuation"].trailing_eps == Decimal("10.00")
    assert summary["valuation"].trailing_pe == Decimal("100.00")
    assert summary["warnings"][0].startswith("The market data labels")
