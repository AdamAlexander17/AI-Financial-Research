# Tests for the check of an uploaded file when the market data is in another currency.
# The real case: Infosys trades in INR and the market data gives its statements in USD.
# Its Excel file is in INR. Before this, the upload compared INR sales with USD sales
# and warned four times that the file was "7958% away from market data".
# Now the market data's sales of each year are converted at the average exchange rate
# of that year first. The rates are fetched once, at upload, and saved.
# The same rates turn the revenue growth of such a company into the currency of its
# share price for the peer table (section 9).
# Nothing here calls Yahoo: the market data and the rates are FAKE sample data.

# 1. Imports
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import FinancialValue, MarketDataError

# the REAL function, taken before the fixture in conftest.py puts "no rates" in its place
from app.integrations.market_data_client import get_average_rates as real_get_average_rates
from app.models.average_exchange_rate import AverageExchangeRate
from app.repositories import exchange_rate_repository
from app.services import (
    company_service,
    financial_merge_service,
    financial_upload_service,
    peer_service,
    report_material_service,
)
from tests.test_chat import login_as
from tests.test_exchange_rate import market, wrong_label  # noqa: F401 (fixtures)
from tests.test_screener_excel_service import make_excel, sample_rows
from tests.test_usage import create_test_user

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)

# the FAKE average rates of these tests: INR for one USD
RATES = {FY26: Decimal("90"), FY25: Decimal("85"), FY24: Decimal("80")}


# 2. FAKE average rates (tests only). "asked" lists every call, so a test can count them.
@pytest.fixture
def average_rates(monkeypatch):
    asked = []

    def rates_of(from_currency, to_currency, year_ends):
        asked.append((from_currency, to_currency, list(year_ends)))
        return {year_end: RATES[year_end] for year_end in year_ends if year_end in RATES}

    monkeypatch.setattr(market_data_client, "get_average_rates", rates_of)
    return asked


#    The file of the right company (test data). The fake market data says sales of
#    1100 USD and 1210 USD. At 85 and 90 INR that is 93,500 and 108,900 rupees:
#    0.00935 and 0.01089 crore, the unit of the file.
def right_file() -> bytes:
    rows = sample_rows()
    rows[4] = ["Sales", 0.00935, 0.01089]
    return make_excel(rows)


#    The file of another company (test data): sales of 800 and 1000 crore
def wrong_file() -> bytes:
    return make_excel(sample_rows())


def upload(db, user, data: bytes):
    return financial_upload_service.upload_screener_excel(db, user, "SAMPLE", "sample.xlsx", data)


def notes_of(db, user) -> list[str]:
    summary = company_service.get_company_summary(db, "SAMPLE", user.organization_id)
    return summary["financials"].notes


# 3. The client function: the average of the daily closing rates of each year.
#    A FAKE Yahoo ticker (tests only): it answers with these daily rates and writes
#    down what was asked.
def fake_history(monkeypatch, closes: dict) -> list:
    asked = []

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, start, end):
            asked.append((self.symbol, start, end))
            index = pd.DatetimeIndex([pd.Timestamp(day, tz="Asia/Kolkata") for day in closes])
            return pd.DataFrame({"Close": list(closes.values())}, index=index)

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)
    return asked


#    Every weekday from the first to the last day
def weekdays(first: date, last: date) -> list[date]:
    days = []
    day = first
    while day <= last:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


#    One rate on every weekday of the year that ends on year_end
def year_of(year_end: date, rate: float) -> dict:
    return {day: rate for day in weekdays(year_end - timedelta(days=364), year_end)}


def test_average_rate_of_each_year(monkeypatch):
    closes = {}
    closes.update(year_of(FY25, 85.0))
    closes.update(year_of(FY26, 90.0))
    asked = fake_history(monkeypatch, closes)

    rates = real_get_average_rates("USD", "INR", [FY26, FY25])

    assert rates == {FY26: Decimal("90"), FY25: Decimal("85")}
    # one call for all years: from a year before the oldest year end to the newest
    assert asked == [("USDINR=X", "2024-03-30", "2026-04-01")]


def test_average_is_taken_over_the_days_of_the_year_only(monkeypatch):
    # the first 100 weekdays at 80, the others at 90
    days = weekdays(FY26 - timedelta(days=364), FY26)
    closes = {}
    for position, day in enumerate(days):
        closes[day] = 80.0 if position < 100 else 90.0
    # a wild rate on the last day of the year before and on the day after the year:
    # both are outside the year
    closes[FY26 - timedelta(days=365)] = 1000.0
    closes[FY26 + timedelta(days=1)] = 1000.0
    fake_history(monkeypatch, closes)

    rates = real_get_average_rates("USD", "INR", [FY26])

    expected = (Decimal("80") * 100 + Decimal("90") * (len(days) - 100)) / len(days)
    assert rates == {FY26: expected.quantize(Decimal("0.000001"))}


def test_a_year_with_too_few_days_is_left_out(monkeypatch):
    closes = year_of(FY26, 90.0)
    # only the last 150 weekdays of the year before were quoted
    for day in weekdays(FY25 - timedelta(days=364), FY25)[-150:]:
        closes[day] = 85.0
    fake_history(monkeypatch, closes)

    rates = real_get_average_rates("USD", "INR", [FY26, FY25])

    assert rates == {FY26: Decimal("90")}


def test_days_without_a_usable_rate_are_skipped(monkeypatch):
    closes = year_of(FY26, 90.0)
    days = list(closes)
    closes[days[0]] = float("nan")
    closes[days[1]] = 0.0
    closes[days[2]] = -5.0
    fake_history(monkeypatch, closes)

    rates = real_get_average_rates("USD", "INR", [FY26])

    assert rates == {FY26: Decimal("90")}


def test_average_rate_with_a_small_unit(monkeypatch):
    # one USD in pence: a hundred times the rate in pounds
    asked = fake_history(monkeypatch, year_of(FY26, 0.8))

    rates = real_get_average_rates("USD", "GBp", [FY26])

    assert asked[0][0] == "USDGBP=X"
    assert rates == {FY26: Decimal("80")}


def test_pounds_and_pence_need_no_market_rate(monkeypatch):
    asked = fake_history(monkeypatch, {})

    assert real_get_average_rates("GBP", "GBp", [FY26, FY25]) == {
        FY26: Decimal("100"), FY25: Decimal("100")
    }
    assert real_get_average_rates("USD", "INR", []) == {}
    assert asked == []


def test_broken_market_data_is_an_error(monkeypatch):
    class BrokenTicker:
        def __init__(self, symbol):
            pass

        def history(self, start, end):
            raise RuntimeError("no connection (test data)")

    monkeypatch.setattr(market_data_client.yf, "Ticker", BrokenTicker)

    with pytest.raises(MarketDataError):
        real_get_average_rates("USD", "INR", [FY26])


# 4. The saved rates
def test_rates_are_saved_and_read_by_pair(db_session):
    exchange_rate_repository.save_average_rates(
        db_session, "USD", "INR", {FY26: Decimal("90"), FY25: Decimal("85")}, "Test data"
    )
    exchange_rate_repository.save_average_rates(
        db_session, "EUR", "INR", {FY26: Decimal("100")}, "Test data"
    )
    db_session.commit()

    assert exchange_rate_repository.get_average_rates(db_session, "USD", "INR") == {
        FY26: Decimal("90"), FY25: Decimal("85")
    }
    assert exchange_rate_repository.get_average_rates(db_session, "EUR", "INR") == {
        FY26: Decimal("100")
    }
    # the other direction is another pair
    assert exchange_rate_repository.get_average_rates(db_session, "INR", "USD") == {}


def test_a_saved_year_is_not_saved_again(db_session):
    exchange_rate_repository.save_average_rates(
        db_session, "USD", "INR", {FY26: Decimal("90")}, "Test data"
    )
    exchange_rate_repository.save_average_rates(
        db_session, "USD", "INR", {FY26: Decimal("95"), FY25: Decimal("85")}, "Test data"
    )
    db_session.commit()

    # the first rate of the year stays, and there is one row for it
    assert exchange_rate_repository.get_average_rates(db_session, "USD", "INR") == {
        FY26: Decimal("90"), FY25: Decimal("85")
    }
    assert db_session.query(AverageExchangeRate).count() == 2


# 5. The comparison itself: every year at its own rate
def test_convert_by_year():
    values = {FY26: Decimal("1210"), FY25: Decimal("1100"), FY24: Decimal("1000")}

    converted = financial_merge_service.convert_by_year(
        values, {FY26: Decimal("90"), FY25: Decimal("85")}
    )

    # a year without a rate cannot be compared: it is left out, not kept unconverted
    assert converted == {FY26: Decimal("108900"), FY25: Decimal("93500")}


def test_pick_check_converts_the_market_side_only():
    uploaded = [
        FinancialValue("income", "revenue", FY26, Decimal("108900")),
        FinancialValue("income", "revenue", FY25, Decimal("93500")),
    ]
    market_records = [
        FinancialValue("income", "revenue", FY26, Decimal("1210")),
        FinancialValue("income", "revenue", FY25, Decimal("1100")),
    ]

    label, file_values, market_values = financial_merge_service.pick_check(
        uploaded, market_records, RATES
    )

    assert label == "Sales"
    assert file_values == {FY26: Decimal("108900"), FY25: Decimal("93500")}
    assert market_values == {FY26: Decimal("108900"), FY25: Decimal("93500")}

    # without rates nothing is converted (one currency, the normal case)
    label, file_values, market_values = financial_merge_service.pick_check(uploaded, market_records)
    assert market_values == {FY26: Decimal("1210"), FY25: Decimal("1100")}


def test_pick_check_uses_net_profit_when_no_sales_year_has_a_rate():
    uploaded = [
        FinancialValue("income", "revenue", FY26, Decimal("108900")),
        FinancialValue("income", "net_income", FY25, Decimal("9350")),
    ]
    market_records = [
        FinancialValue("income", "revenue", FY26, Decimal("1210")),
        FinancialValue("income", "net_income", FY25, Decimal("110")),
    ]

    # only the year ended March 2025 has a rate: sales cannot be compared, net profit can
    label, file_values, market_values = financial_merge_service.pick_check(
        uploaded, market_records, {FY25: Decimal("85")}
    )

    assert label == "Net profit"
    assert market_values == {FY25: Decimal("9350")}

    # no rate at all: nothing in common, and the market side is empty, not unconverted
    label, file_values, market_values = financial_merge_service.pick_check(
        uploaded, market_records, {}
    )
    assert label == "Sales"
    assert market_values == {}


def test_sales_notes_with_rates():
    market_records = [
        FinancialValue("income", "revenue", FY26, Decimal("1210")),
        FinancialValue("income", "revenue", FY25, Decimal("1100")),
    ]
    right = [
        FinancialValue("income", "revenue", FY26, Decimal("108900")),
        # 4% above 93,500: inside the limit
        FinancialValue("income", "revenue", FY25, Decimal("97240")),
    ]
    wrong = [
        FinancialValue("income", "revenue", FY26, Decimal("108900")),
        # 6% above: outside
        FinancialValue("income", "revenue", FY25, Decimal("99110")),
    ]

    assert financial_merge_service.sales_notes(right, market_records, RATES) == []
    notes = financial_merge_service.sales_notes(wrong, market_records, RATES)
    assert len(notes) == 1
    assert "differs from market data by more than 5% in 1 of 2 years" in notes[0]
    # the same file against unconverted numbers is far off in both years
    notes = financial_merge_service.sales_notes(right, market_records)
    assert "in 2 of 2 years" in notes[0]


# 6. The rates of a company: fetched once, then read from the database
def test_rates_are_fetched_once_and_saved(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    company = company_service.get_company(db_session, "SAMPLE")

    first = company_service.average_rates(db_session, company, [FY26, FY25], fetch=True)
    db_session.commit()
    assert first == {FY26: Decimal("90"), FY25: Decimal("85")}
    assert average_rates == [("USD", "INR", [FY26, FY25])]

    # the second time only the year that is not saved yet is asked for
    second = company_service.average_rates(db_session, company, [FY26, FY25, FY24], fetch=True)
    assert second == RATES
    assert average_rates[1:] == [("USD", "INR", [FY24])]

    # all saved: no outside call
    company_service.average_rates(db_session, company, [FY26, FY25, FY24], fetch=True)
    assert len(average_rates) == 2


def test_without_fetch_only_the_saved_rates_are_read(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    company = company_service.get_company(db_session, "SAMPLE")
    exchange_rate_repository.save_average_rates(
        db_session, "USD", "INR", {FY26: Decimal("90")}, "Test data"
    )

    rates = company_service.average_rates(db_session, company, [FY26, FY25], fetch=False)

    assert rates == {FY26: Decimal("90")}
    assert average_rates == []


def test_rates_that_cannot_be_fetched_give_no_rates(db_session, market):
    # the fixture in conftest.py: the market data raises an error
    market["statement_currency"]["SAMPLE"] = "USD"
    company = company_service.get_company(db_session, "SAMPLE")

    rates = company_service.average_rates(db_session, company, [FY26], fetch=True)

    assert rates == {}
    assert db_session.query(AverageExchangeRate).count() == 0


def test_rates_of_a_share_priced_in_pence_are_in_pounds(db_session, market, average_rates):
    # a file is in the currency itself, never in its hundredth
    market["statement_currency"]["SAMPLE"] = "USD"
    market["price_currency"]["SAMPLE"] = "GBp"
    company = company_service.get_company(db_session, "SAMPLE")

    company_service.average_rates(db_session, company, [FY26], fetch=True)

    assert average_rates == [("USD", "GBP", [FY26])]


# 7. The upload: the file of the right company passes, the file of another one does not
def test_right_file_in_two_currencies_gives_no_warning(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)

    result = upload(db_session, user, right_file())

    assert result.warnings == []
    # every year of the market data was asked for in one call, and the rates are saved
    assert average_rates == [("USD", "INR", [FY24, FY25, FY26])]
    assert exchange_rate_repository.get_average_rates(db_session, "USD", "INR") == RATES


def test_wrong_file_in_two_currencies_is_warned_about(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)

    result = upload(db_session, user, wrong_file())

    assert len(result.warnings) == 3
    assert "Sales for the year ended 2025-03-31:" in result.warnings[0]
    assert "Sales for the year ended 2026-03-31:" in result.warnings[1]
    assert "Check that the file belongs to this company" in result.warnings[1]
    # the reader is told that the market data was converted, and how
    assert result.warnings[2] == (
        "For this check the market data's numbers were converted from USD to INR at the "
        "average exchange rate of each year."
    )


def test_file_that_fits_only_unconverted_is_warned_about(db_session, market, average_rates):
    # sales of 1100 and 1210 rupees: the market data's numbers, but not in INR
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    rows = sample_rows()
    rows[4] = ["Sales", 0.00011, 0.000121]

    result = upload(db_session, user, make_excel(rows))

    assert len(result.warnings) == 3
    assert "away from market data" in result.warnings[0]


def test_without_rates_the_upload_says_that_nothing_was_checked(db_session, market):
    # the fixture in conftest.py: no average rates can be fetched
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)

    result = upload(db_session, user, right_file())

    assert result.warnings == [
        "The uploaded file could not be checked against market data: the market data "
        "statements are in USD, and no average exchange rate of their years was found."
    ]
    # the file is saved all the same: the user decides
    assert result.years == 2


def test_one_currency_asks_for_no_rates(db_session, market, average_rates):
    user = create_test_user(db_session)

    # the right file of the INR company would be 1100 and 1210 rupees
    rows = sample_rows()
    rows[4] = ["Sales", 0.00011, 0.000121]
    result = upload(db_session, user, make_excel(rows))

    assert result.warnings == []
    assert average_rates == []
    assert db_session.query(AverageExchangeRate).count() == 0


def test_a_label_proven_wrong_asks_for_no_rates(
    db_session, wrong_label, average_rates, monkeypatch
):
    # the market data says USD, but its numbers are proven to be INR (see
    # test_exchange_rate.py, section 13): the file is compared as it is
    from app.integrations.market_data_client import ExchangeRate

    def rate_of_93(from_currency, to_currency):
        return ExchangeRate(from_currency, to_currency, Decimal("93"), None, "Test data rate")

    monkeypatch.setattr(market_data_client, "get_exchange_rate", rate_of_93)
    user = create_test_user(db_session)
    rows = sample_rows()
    rows[4] = ["Sales", 0.00011, 0.000121]

    result = upload(db_session, user, make_excel(rows))

    assert result.warnings == []
    assert average_rates == []


def test_the_upload_route_gives_the_warnings(client, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    headers = login_as(client, "a@example.com")
    excel_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    def send(data: bytes):
        files = {"file": ("sample.xlsx", data, excel_type)}
        return client.post("/companies/SAMPLE/financials", headers=headers, files=files)

    response = send(right_file())
    assert response.status_code == 201
    assert response.json()["warnings"] == []

    response = send(wrong_file())
    assert response.status_code == 201
    assert len(response.json()["warnings"]) == 3


# 8. The summary repeats the result of the check, and makes no outside call for it
def test_summary_of_the_right_file_has_no_sales_note(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    upload(db_session, user, right_file())
    calls = len(average_rates)

    notes = notes_of(db_session, user)

    assert len(notes) == 1
    assert "nothing was filled in from them" in notes[0]
    assert len(average_rates) == calls


def test_summary_of_the_wrong_file_keeps_the_warning(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    upload(db_session, user, wrong_file())
    calls = len(average_rates)

    notes = notes_of(db_session, user)

    assert len(notes) == 3
    assert "Sales: the uploaded file differs from market data by more than 5% in 2 of 2 years" in notes[0]
    assert notes[1].startswith("For this check the market data's numbers were converted from USD to INR")
    assert "nothing was filled in from them" in notes[2]
    assert len(average_rates) == calls


def test_summary_without_saved_rates_says_that_nothing_was_checked(db_session, market):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    upload(db_session, user, right_file())

    notes = notes_of(db_session, user)

    assert len(notes) == 2
    assert notes[0] == (
        "The uploaded file could not be checked against market data: the market data "
        "statements are in USD, and no average exchange rate of their years was found."
    )
    assert "nothing was filled in from them" in notes[1]


def test_summary_never_fetches_rates(db_session, market, average_rates):
    # the file was uploaded while no rates could be fetched; later they could be.
    # The summary still asks nobody: only a new upload fetches.
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)

    def no_rates(from_currency, to_currency, year_ends):
        raise MarketDataError("No average exchange rates (test data)")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(market_data_client, "get_average_rates", no_rates)
        upload(db_session, user, right_file())

    notes = notes_of(db_session, user)

    assert average_rates == []
    assert notes[0].startswith("The uploaded file could not be checked against market data")

    # the second upload fetches them, and the note is gone
    upload(db_session, user, right_file())
    assert len(notes_of(db_session, user)) == 1


def test_the_numbers_of_the_file_are_not_changed_by_the_check(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"
    user = create_test_user(db_session)
    upload(db_session, user, right_file())

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    # the file's own sales, in rupees; nothing of the market data is mixed in
    newest = summary["years"][0]
    assert newest.period_end == FY26
    assert newest.revenue == Decimal("108900")
    assert summary["statement_currency"] == "INR"
    assert summary["financials"].filled_from_market == []
    assert summary["exchange_rate"] is None


# 9. Revenue growth in the peer table. A growth figure is not free of its currency:
#    the real case is Infosys, whose sales grew 4.57% in USD and 9.61% in INR in the
#    same year. Next to peers that report in INR, the USD figure made the report say
#    that Infosys grew slower than its peers. So the growth of a company in two
#    currencies is turned into the currency of its share price with the average rates
#    of the two years, and it is left out when a rate is missing.
#    In the fake market data every company's sales are 1000, 1100 and 1210: 10% a year.
#    With the fake rates of 80, 85 and 90:
#        year to March 2026: 1.10 x 90 / 85 - 1 = 16.47%
#        year to March 2025: 1.10 x 85 / 80 - 1 = 16.88%
def organization_of(db) -> int:
    return create_test_user(db).organization_id


def peers_of_sample(db):
    comparison = peer_service.get_peer_comparison(db, "SAMPLE", organization_of(db))
    return comparison, {row.ticker: row for row in comparison.peers}


def test_growth_of_a_peer_in_two_currencies_is_converted(db_session, market, average_rates):
    market["statement_currency"]["USDCO"] = "USD"

    comparison, by_ticker = peers_of_sample(db_session)

    assert by_ticker["ONE"].revenue_growth_pct == Decimal("10.00")
    assert by_ticker["USDCO"].revenue_growth_pct == Decimal("16.47")
    # the median of 10.00 and 16.47; with the USD figure it would be 10.00
    assert comparison.median.revenue_growth_pct == Decimal("13.24")
    # the row says what was done, and where the rates come from
    assert by_ticker["USDCO"].growth_rate_source == market_data_client.AVERAGE_RATE_SOURCE
    assert by_ticker["USDCO"].warnings[-1] == (
        "The revenue growth of this company is shown in INR: its USD revenue grew at "
        "another rate, and the growth was converted with the average exchange rates of "
        "the two years."
    )
    # a company in one currency is not touched
    assert by_ticker["ONE"].growth_rate_source is None
    assert by_ticker["ONE"].warnings == []
    # the other ratios divide two numbers of one year and one currency: unchanged
    assert by_ticker["USDCO"].net_margin_pct == by_ticker["ONE"].net_margin_pct


def test_growth_without_rates_is_left_out(db_session, market):
    # the fixture in conftest.py: no average rates can be fetched
    market["statement_currency"]["USDCO"] = "USD"

    comparison, by_ticker = peers_of_sample(db_session)

    assert by_ticker["USDCO"].revenue_growth_pct is None
    assert by_ticker["USDCO"].growth_rate_source is None
    # the USD figure does not count in the median either
    assert comparison.median.revenue_growth_pct == Decimal("10.00")
    assert by_ticker["USDCO"].warnings[-1] == (
        "The revenue growth of this company is measured in USD and could not be "
        "converted into INR, so it is left out."
    )


def test_growth_needs_the_rates_of_both_years(db_session, market, monkeypatch):
    market["statement_currency"]["USDCO"] = "USD"

    def only_the_newest_year(from_currency, to_currency, year_ends):
        return {FY26: Decimal("90")}

    monkeypatch.setattr(market_data_client, "get_average_rates", only_the_newest_year)

    comparison, by_ticker = peers_of_sample(db_session)

    # the rate of the year before is missing: no growth, not a growth at one rate
    assert by_ticker["USDCO"].revenue_growth_pct is None
    assert "could not be converted" in by_ticker["USDCO"].warnings[-1]


def test_growth_of_the_company_itself_is_converted(db_session, market, average_rates):
    market["statement_currency"]["SAMPLE"] = "USD"

    comparison, by_ticker = peers_of_sample(db_session)

    assert comparison.company.revenue_growth_pct == Decimal("16.47")
    assert comparison.company.growth_rate_source == market_data_client.AVERAGE_RATE_SOURCE
    # its own summary keeps the growth of its statements: the amounts there are in USD
    summary = company_service.get_company_summary(db_session, "SAMPLE")
    assert summary["years"][0].revenue_growth_pct == Decimal("10.00")


def test_pooled_growth_of_the_peers_is_converted(db_session, market, average_rates):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = organization_of(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    growth = peer_service.pool_peer_growth(db_session, comparison, organization_id)

    # ONE: 10% and 10%. USDCO: both years in INR.
    assert sorted(growth.rates) == [
        Decimal("10.00"), Decimal("10.00"), Decimal("16.47"), Decimal("16.88")
    ]
    assert growth.peer_count == 2


def test_pooled_growth_without_rates_leaves_the_peer_out(db_session, market):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = organization_of(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    growth = peer_service.pool_peer_growth(db_session, comparison, organization_id)

    # a growth in USD is not mixed into the growth figures in INR
    assert growth.rates == [Decimal("10.00"), Decimal("10.00")]
    assert growth.peer_count == 1


def test_one_currency_table_asks_for_no_rates(db_session, market, average_rates):
    comparison, by_ticker = peers_of_sample(db_session)

    assert average_rates == []
    assert by_ticker["USDCO"].revenue_growth_pct == Decimal("10.00")
    assert by_ticker["USDCO"].warnings == []


def test_rates_for_the_growth_are_saved(db_session, market, average_rates):
    market["statement_currency"]["USDCO"] = "USD"
    organization_id = organization_of(db_session)

    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)
    calls = len(average_rates)
    assert calls == 1
    db_session.rollback()

    # the rates were committed, so the second table asks nobody
    assert exchange_rate_repository.get_average_rates(db_session, "USD", "INR") == RATES
    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)
    assert len(average_rates) == calls


def test_a_label_proven_wrong_needs_no_conversion(
    db_session, wrong_label, average_rates, monkeypatch
):
    # the statements are read as INR (test_exchange_rate.py, section 13): the growth
    # is in INR already
    from app.integrations.market_data_client import ExchangeRate

    def rate_of_93(from_currency, to_currency):
        return ExchangeRate(from_currency, to_currency, Decimal("93"), None, "Test data rate")

    monkeypatch.setattr(market_data_client, "get_exchange_rate", rate_of_93)

    comparison, by_ticker = peers_of_sample(db_session)

    assert comparison.company.revenue_growth_pct == Decimal("10.00")
    assert comparison.company.growth_rate_source is None
    assert average_rates == []


def test_the_report_line_of_a_converted_growth_names_the_rates(db_session, market, average_rates):
    market["statement_currency"]["USDCO"] = "USD"
    comparison, by_ticker = peers_of_sample(db_session)
    material = {}

    report_material_service.add_peer_facts(material, comparison)

    growth_lines = [
        source for source in material[report_material_service.PEERS]
        if source.text.startswith("Revenue growth, ")
    ]
    converted = [source for source in growth_lines if "(USDCO)" in source.text]
    plain = [source for source in growth_lines if "(ONE)" in source.text]
    assert len(converted) == 1 and len(plain) == 1
    assert "16.47%" in converted[0].text
    assert converted[0].origin.endswith(
        ". Average exchange rates of the two years: Yahoo Finance (average of daily closes)"
    )
    assert "exchange rate" not in plain[0].origin.lower()
    # and the note of the row is one of the lines the writer gets
    notes = [
        source.text for source in material[report_material_service.PEERS]
        if source.text.startswith("Note about USDCO")
    ]
    assert any("the growth was converted" in note for note in notes)


def test_a_company_without_a_growth_of_its_own_gets_no_growth_note(
    db_session, market, average_rates, monkeypatch
):
    # one year of numbers: there is no growth in any currency, so nothing is said about it
    market["statement_currency"]["USDCO"] = "USD"
    full_values = market_data_client.get_financial_values

    def one_year_for_usdco(ticker):
        values = full_values(ticker)
        if ticker != "USDCO":
            return values
        return [value for value in values if value.period_end not in (FY25, FY24)]

    monkeypatch.setattr(market_data_client, "get_financial_values", one_year_for_usdco)

    comparison, by_ticker = peers_of_sample(db_session)

    assert by_ticker["USDCO"].revenue_growth_pct is None
    assert by_ticker["USDCO"].growth_rate_source is None
    assert not any("revenue growth" in warning for warning in by_ticker["USDCO"].warnings)
    # the peer in one currency still has its growth
    assert by_ticker["ONE"].revenue_growth_pct == Decimal("10.00")
