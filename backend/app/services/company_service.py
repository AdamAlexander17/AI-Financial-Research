# 1. Imports
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations import market_data_client
from app.models.company import Company
from app.repositories import (
    annual_report_repository,
    company_repository,
    exchange_rate_repository,
    financial_upload_repository,
    shareholding_repository,
)
from app.integrations.market_data_client import QUARTER_STATEMENT, MarketDataError
from app.services import financial_merge_service, ratio_service, shareholding_service
from app.services.financial_math_service import round_two_places

# 2. How long the saved financial statements stay fresh.
CACHE_HOURS = 24

#    How long a fetched price is used again. One report asks for the same company
#    several times within seconds (summary, peer table, estimates). With a new price
#    every time, one report showed two values of the same P/E: 19.77 and 19.74.
#    One minute keeps the price fresh and the report in agreement with itself.
PRICE_CACHE_SECONDS = 60


# 3. Are the saved financial statements still fresh?
def statements_are_fresh(company: Company | None) -> bool:
    if company is None or company.financials_fetched_at is None:
        return False
    age = datetime.now(timezone.utc) - company.financials_fetched_at
    return age < timedelta(hours=CACHE_HOURS)


#    Was the price fetched within the last minute?
def price_is_fresh(company: Company | None) -> bool:
    if company is None or company.fetched_at is None:
        return False
    age = datetime.now(timezone.utc) - company.fetched_at
    return age < timedelta(seconds=PRICE_CACHE_SECONDS)


#    Put the rate "statement currency -> price currency" on the company row, or empty
#    it. It is empty for a company with one currency, and when no rate could be fetched:
#    the summary then shows no P/E and says why (see 5b).
def save_exchange_rate(company: Company) -> None:
    company.exchange_rate = None
    company.exchange_rate_time = None
    company.exchange_rate_source = None
    if not currencies_differ(company):
        return

    try:
        rate = market_data_client.get_exchange_rate(company.financial_currency, company.currency)
    except MarketDataError:
        # the company itself was found, so a missing rate must not stop the request
        return
    company.exchange_rate = rate.rate
    company.exchange_rate_time = rate.rate_time
    company.exchange_rate_source = rate.source


# 4. Get a company: the price from the market data (at most one minute old),
#    the statements from the database when they are fresh
def get_company(db: Session, ticker: str) -> Company:
    ticker = ticker.strip().upper()

    # 4a. Fetched a moment ago, with statements that are still fresh: use it as it is
    saved = company_repository.get_company_by_ticker(db, ticker)
    if price_is_fresh(saved) and statements_are_fresh(saved):
        return saved

    #     Otherwise the profile and the price come from the market data
    profile = market_data_client.get_company_profile(ticker)

    # 4b. Check the saved statements BEFORE saving the new profile
    fresh = statements_are_fresh(saved)

    # 4c. Save the new profile and price
    company = company_repository.save_company(db, profile)

    #     Statements in another currency than the share price: the rate between the two
    #     is fetched now, so the rate and the price are of the same moment
    save_exchange_rate(company)

    # 4d. Fetch the statements again only when they are missing or old
    if not fresh:
        values = market_data_client.get_financial_values(ticker)
        company_repository.replace_financial_records(
            db, company.id, profile.source, profile.fetched_at, values
        )
        company.financials_fetched_at = profile.fetched_at

    db.commit()
    return company


# 5. Banks, lenders and insurers: the industry names the market data uses for them.
#    Their EBITDA, ROCE and debt to equity are not meaningful (see ratio_service section 8).
LENDER_INDUSTRY_PREFIXES = (
    "Banks",
    "Insurance -",
    "Mortgage Finance",
    "Financial Conglomerates",
)

#    "Credit Services" holds two kinds of companies: lenders (loans, credit cards) and
#    payment networks, which lend nothing. A lender pays a lot of interest on the money
#    it borrows; a payment network pays almost none. Real numbers: lenders 15% to 60%
#    of revenue, payment networks 1% to 2%.
MIXED_INDUSTRY = "Credit Services"
LENDER_MIN_INTEREST_SHARE_PCT = Decimal("10")
LENDER_NOTE = (
    "This is a bank, lender or insurer. EBITDA, free cash flow, debt to equity, ROCE, "
    "debtor days, inventory days, days payable, the cash conversion cycle and working "
    "capital days are not meaningful for it and are not shown."
)


#    Why some years have no working capital days although their numbers are there
#    (see ratio_service section 5b). None when no year was left out.
def working_capital_days_note(years) -> str | None:
    dates = sorted(str(year.period_end) for year in years if year.working_capital_days_left_out)
    if not dates:
        return None
    word = "year" if len(dates) == 1 else "years"
    return (
        f"Working capital days are not shown for the {word} ended {', '.join(dates)}: "
        "the company then held short-term investments worth more than "
        f"{ratio_service.MAX_INVESTMENT_DAYS} days of sales. They are part of the current "
        "assets, and the market data does not say how much of them is used in the business, "
        "so the number would not be reliable."
    )


def is_lender(company: Company, records) -> bool:
    if not company.industry:
        return False
    if company.industry.startswith(LENDER_INDUSTRY_PREFIXES):
        return True
    if company.industry != MIXED_INDUSTRY:
        return False

    # the mixed industry: look at interest as a share of revenue in the newest year
    revenue = financial_merge_service.values_by_year(records, "revenue")
    interest = financial_merge_service.values_by_year(records, "interest_expense")
    for period_end in sorted(set(revenue) & set(interest), reverse=True):
        if revenue[period_end] > 0:
            share = interest[period_end] / revenue[period_end] * 100
            return share >= LENDER_MIN_INTEREST_SHARE_PCT
    # no numbers to decide with: hide the ratios. A missing number is better than a wrong one.
    return True


# 5b. Statements in one currency, share price in another (Infosys: USD and INR).
#     EPS divided into the price would mix the two: a P/E of 1,337 where the real one is
#     about 15. So the EPS is first turned into the currency of the share price, with
#     the exchange rate that was fetched together with the price. Nothing else is
#     converted: revenue, profit and the EPS itself are shown in the statement currency.
#     Without a rate the P/E is not calculated at all, and neither when the converted
#     P/E does not pass the check of 5c.
def currencies_differ(company: Company) -> bool:
    if not company.financial_currency or not company.currency:
        return False
    return company.financial_currency != company.currency


#     The rate that was used, with everything a reader needs to check it
@dataclass
class RateUsed:
    # the currency of the statements and the EPS
    from_currency: str
    # the currency of the share price
    to_currency: str
    # how many units of to_currency one unit of from_currency is
    rate: Decimal
    # when the rate was quoted (None for pence and pounds: that is a definition)
    rate_time: datetime | None
    source: str


#     The rate of a company with two currencies. None when it has one currency, or
#     when no rate could be fetched.
def rate_of(company: Company) -> RateUsed | None:
    if not currencies_differ(company) or company.exchange_rate is None:
        return None
    return RateUsed(
        from_currency=company.financial_currency,
        to_currency=company.currency,
        rate=company.exchange_rate,
        rate_time=company.exchange_rate_time,
        source=company.exchange_rate_source or company.source,
    )


#     The rate as text, the same everywhere it is shown. Two pieces:
#     the sum itself:      "1 USD = 93.495 INR"
#     where it is from:    "Yahoo Finance, rate of 2026-12-28 10:04 UTC"
def rate_number_text(rate: Decimal) -> str:
    # six significant digits are enough to check the sum, and zeros at the end are
    # cut: 93.4950000000 -> "93.495", 0.0106957590 -> "0.0106958", 100.0000 -> "100"
    rounded = Decimal(f"{rate:.6g}")
    return f"{rounded.normalize():f}"


def rate_pair_text(rate: RateUsed) -> str:
    return f"1 {rate.from_currency} = {rate_number_text(rate.rate)} {rate.to_currency}"


def rate_origin_text(rate: RateUsed) -> str:
    if rate.rate_time is None:
        return rate.source
    quoted = f"{rate.rate_time.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC"
    return f"{rate.source}, rate of {quoted}"


#     Both together: "1 USD = 93.495 INR (Yahoo Finance, rate of 2026-12-28 10:04 UTC)"
def rate_text(rate: RateUsed) -> str:
    return f"{rate_pair_text(rate)} ({rate_origin_text(rate)})"


#     The note when the EPS was converted
def converted_note(company: Company, rate: RateUsed) -> str:
    # a market rate moves every day, so the reader is told which day's rate it is.
    # Pence and pounds never move: nothing to say there.
    which_day = ""
    if rate.rate_time is not None:
        which_day = (
            " This is the rate of the day of the share price, not the rate of the year "
            "the profit was earned in."
        )
    return (
        f"The financial statements of this company are in {company.financial_currency} "
        f"and its share price is in {company.currency}. For the P/E, the trailing P/E and "
        f"the valuation grid the EPS is converted at {rate_text(rate)}.{which_day} "
        f"Every amount from the statements, and the EPS, is shown in {company.financial_currency}."
    )


# 5c. Is the conversion right? The market data labels the currency of the statements,
#     and that label can be wrong: for HCL Technologies it said USD while every number
#     was in INR. Converted at 93 INR for one USD, a real P/E of 21 became 0.25.
#     So the P/E on the converted EPS is held against the P/E the market data states
#     itself. A P/E is a price divided by a profit per share: it has no currency, so the
#     two can be compared directly. A wrong label moves ours by the whole exchange rate
#     (93 times for USD and INR, 100 times for pounds and pence). A real difference,
#     like another twelve months or a one-off item, is far smaller.
#     Known limit: between two currencies of almost the same value (USD, EUR, GBP, CHF,
#     CAD, AUD, SGD) a wrong label moves the P/E by less than this factor and is not found.
PE_CHECK_FACTOR = Decimal("3")

#     Why an EPS was not converted. These words go into the notes the reader sees.
NO_RATE = "the exchange rate between them is not available right now"
NO_YARDSTICK = (
    "the converted EPS could not be checked, because there is no P/E of this company "
    "to hold it against"
)
LABEL_IN_DOUBT = (
    "a P/E on the converted EPS does not fit the P/E the market data states itself, so "
    "the currency label of the statements may be wrong"
)


#     Returns None when the converted P/E passes, otherwise the reason it does not.
#     market_pe: the P/E of the last twelve months as the market data states it.
def conversion_problem(valuation, market_pe: Decimal | None) -> str | None:
    # our P/E of the same twelve months when we have it, otherwise of the last full year
    ours = valuation.trailing_pe
    if ours is None:
        ours = valuation.pe
    # nothing to compare: a number that cannot be checked is not shown
    if ours is None or market_pe is None:
        return NO_YARDSTICK
    if ours * PE_CHECK_FACTOR < market_pe or ours > market_pe * PE_CHECK_FACTOR:
        return LABEL_IN_DOUBT
    return None


#     The note when the EPS was not converted. problem is one of the three reasons above.
def currency_warning(company: Company, problem: str) -> str:
    # a label in doubt is not stated as a fact, and the reader is asked to take care
    start = "The financial statements"
    end = (
        f"Every amount from the statements, and the EPS, is in {company.financial_currency}."
    )
    if problem == LABEL_IN_DOUBT:
        start = "The market data says the financial statements"
        end = (
            f"The amounts from the statements, and the EPS, are shown in "
            f"{company.financial_currency} as the market data labels them: read them with care."
        )
    return (
        f"{start} of this company are in {company.financial_currency} "
        f"and its share price is in {company.currency}. P/E is not calculated and estimated "
        "EPS is not multiplied by a P/E, because that would mix two currencies and "
        f"{problem}. {end}"
    )


# 5d. A label that is proven wrong. For HCL Technologies the market data said "USD"
#     and every number was in INR. Leaving it at that would show a revenue of
#     1,301,440 million "USD" where the company earned 130,144 crore rupees.
#     The label is set aside only when three things hold together:
#     1. The two currencies are far apart in value (5 times or more), so one reading
#        cannot be mistaken for the other.
#     2. The P/E on the EPS as it stands, NOT converted, agrees with the P/E the market
#        data states itself. Then the EPS is in the currency of the share price.
#     3. The newest revenue of the statements, divided by the revenue of the last twelve
#        months that the market data states on its own, comes out at the exchange rate.
#        That second revenue is in the labelled currency, so the first one is in the
#        currency of the share price: the amounts are, like the EPS.
#     When one of them fails, nothing is concluded: the company stays a company with
#     two currencies and goes through 5b and 5c.
#     Of 116 real listings with two currencies the three hold for five: HCL Technologies
#     (on two exchanges), Vale, Petrobras and YPF (see architecture/exchange-rate.md).
LABEL_MIN_RATE = Decimal("5")
SAME_PE_LIMIT_PCT = Decimal("25")
SAME_REVENUE_LIMIT_PCT = Decimal("40")


#     Is "a" within limit_pct percent of "b"?
def is_near(a: Decimal, b: Decimal, limit_pct: Decimal) -> bool:
    return abs(a - b) <= abs(b) * limit_pct / 100


#     Point 3: the newest revenue of the statements against the market data's own
#     revenue of the last twelve months. Read in the labelled currency the two would be
#     about equal. When the first is "rate" times the second, it is in the price currency.
#     A company without a revenue line (a bank) cannot be proven this way.
def revenue_fits_price_currency(company: Company, records) -> bool:
    trailing = company.market_trailing_revenue
    rate = company.exchange_rate
    if not trailing or rate is None:
        return False
    periods = ratio_service.group_by_period(records)
    for period_end in sorted(periods, reverse=True):
        revenue = periods[period_end].get("revenue")
        if revenue is None:
            continue
        if revenue <= 0:
            return False
        return is_near(revenue / trailing, rate, SAME_REVENUE_LIMIT_PCT)
    return False


#     records and quarterly: the statements of the market data, as they were fetched
def reads_as_price_currency(company: Company, records, quarterly) -> bool:
    rate = company.exchange_rate
    market_pe = company.market_trailing_pe
    if rate is None or market_pe is None:
        return False

    # 1. the two currencies are far apart in value
    if Decimal("1") / LABEL_MIN_RATE < rate < LABEL_MIN_RATE:
        return False

    # 2. the P/E on the EPS as it stands agrees with the market data's own P/E
    valuation = ratio_service.calculate_valuation(
        company.price, share_count(company), records, quarterly
    )
    ours = valuation.trailing_pe
    if ours is None:
        ours = valuation.pe
    if ours is None or not is_near(ours, market_pe, SAME_PE_LIMIT_PCT):
        return False

    # 3. the amounts of the statements are in the currency of the share price too
    return revenue_fits_price_currency(company, records)


#     The note when the label was set aside. It says what was concluded, from what,
#     and that it is our conclusion.
def wrong_label_note(company: Company) -> str:
    return (
        f"The market data labels the financial statements of this company as "
        f"{company.financial_currency}, but its numbers fit {company.currency}, the "
        "currency of the share price: the P/E on the EPS as it stands agrees with the P/E "
        "the market data states itself, and the revenue of the statements fits the market "
        "data's own revenue of the last twelve months only in that currency. The statements "
        f"are read as {company.currency}. This is a conclusion of this app, not a statement "
        "of the market data."
    )


#     Are the statements of the market data in another currency than the share price,
#     after the check of the label? The summary decides this the same way (see 6c).
#     The annual report reader asks it before it pays for a page.
def statements_in_other_currency(db: Session, company: Company) -> bool:
    if not currencies_differ(company):
        return False
    records = company_repository.get_financial_records(db, company.id)
    quarterly = company_repository.get_quarterly_records(db, company.id)
    return not reads_as_price_currency(company, records, quarterly)


# 5e. A share price in a hundredth of a currency: London quotes in pence ("GBp").
#     Price times number of shares is then a market cap in pence. Nobody reads a market
#     cap in pence, so it is shown in the currency itself: divided by 100, in "GBP".
#     This needs no exchange rate: 100 pence are one pound.
def main_currency(currency: str | None) -> str | None:
    return market_data_client.SMALL_UNITS.get(currency, currency)


def in_main_currency(amount: Decimal | None, currency: str | None) -> Decimal | None:
    if amount is None or currency not in market_data_client.SMALL_UNITS:
        return amount
    return round_two_places(amount / market_data_client.SMALL_PER_MAIN)


#     The same company with a file uploaded by the organization: the file is in the
#     currency of the share price, so the market statements are left out completely.
def market_statements_left_out_note(company: Company) -> str:
    return (
        f"The market data statements of this company are in {company.financial_currency}, "
        f"not in {company.currency}, so nothing was filled in from them: every yearly "
        "number comes from the uploaded file."
    )


# 5f. A file in the currency of the share price is still checked against the market
#     statements in the other currency: is it the file of this company?
#     Sales and profit are earned over a whole year, so the market data's number of
#     each year is converted at the average rate of that year. A real case (Infosys):
#     file sales / market sales gives 80.59, 82.79, 84.55 and 88.63 for four years, and
#     the average rates of those years were 80.31, 82.79, 84.54 and 88.34: all four
#     within half a percent. The rate of today (93.43) would be up to 14% off.
#     The average of a past year never changes, so a rate is fetched once, at upload,
#     and saved. fetch=False reads only the saved rates: a summary makes no outside call.
#     Returns {year end: rate}; a year without a rate is not in it.
def average_rates(
    db: Session, company: Company, year_ends: list[date], fetch: bool
) -> dict[date, Decimal]:
    from_currency = company.financial_currency
    to_currency = main_currency(company.currency)
    saved = exchange_rate_repository.get_average_rates(db, from_currency, to_currency)

    missing = [year_end for year_end in year_ends if year_end not in saved]
    if fetch and missing:
        try:
            fetched = market_data_client.get_average_rates(from_currency, to_currency, missing)
        except MarketDataError:
            # no rates: the file is "not checked", and a note says so
            fetched = {}
        exchange_rate_repository.save_average_rates(
            db, from_currency, to_currency, fetched, market_data_client.AVERAGE_RATE_SOURCE
        )
        saved.update(fetched)

    rates = {}
    for year_end in year_ends:
        if year_end in saved:
            rates[year_end] = saved[year_end]
    return rates


def file_not_checked_note(company: Company) -> str:
    return (
        "The uploaded file could not be checked against market data: the market data "
        f"statements are in {company.financial_currency}, and no average exchange rate "
        "of their years was found."
    )


def converted_for_check_note(company: Company) -> str:
    return (
        f"For this check the market data's numbers were converted from "
        f"{company.financial_currency} to {main_currency(company.currency)} at the "
        "average exchange rate of each year."
    )


#     The notes of that check for the summary. Nothing when the file fits.
def other_currency_sales_notes(
    db: Session, company: Company, uploaded, market_records
) -> list[str]:
    year_ends = sorted({record.period_end for record in market_records})
    rates = average_rates(db, company, year_ends, fetch=False)
    if not rates:
        return [file_not_checked_note(company)]

    notes = financial_merge_service.sales_notes(uploaded, market_records, rates)
    if notes:
        notes.append(converted_for_check_note(company))
    return notes


def annual_report_left_out_note(company: Company) -> str:
    return (
        "The numbers read from the uploaded annual report were not used: the market data "
        f"statements are in {company.financial_currency}, and mixing them with the annual "
        "report would mix two currencies."
    )


# 5c. A check of the balance sheet. The market data states equity twice: in the balance
#     sheet, and as book value per share. For HDFC Bank the two differ by a third, and
#     ROE came out at 8.63% where the market data's own figure was 11%. We cannot say
#     which is right, so the reader is told.
#     Only "balance sheet far above book value" is reported: the other way round is
#     normal for a growing company, because book value is the newer number.
EQUITY_GAP_LIMIT = Decimal("1.25")


#     Helper: the newest record of one item
def newest_record(records, item: str):
    newest = None
    for record in records:
        if record.item == item and (newest is None or record.period_end > newest.period_end):
            newest = record
    return newest


def equity_warning(company: Company, records) -> str | None:
    book_value = company.book_value_per_share
    if book_value is None or book_value <= 0:
        return None

    # the equity of the newest year; a number from an uploaded file is not checked,
    # the file is the company's own
    equity = newest_record(records, "total_equity")
    if equity is None or equity.source != company.source:
        return None

    # the number of shares of the same year
    shares = None
    for record in records:
        if record.item == "shares" and record.period_end == equity.period_end:
            shares = record.value
    if not shares or shares <= 0:
        return None

    per_share = equity.value / shares
    if per_share <= book_value * EQUITY_GAP_LIMIT:
        return None
    return (
        "The market data gives two equity figures that do not agree: "
        f"{per_share:,.2f} per share in the balance sheet of the year ended "
        f"{equity.period_end}, and a book value of {book_value:,.2f} per share. "
        "ROE is calculated from the balance sheet and may differ from the company's "
        "own filings."
    )


# 5g. The number of shares. The market data has two counts. One counts the shares of
#     the class behind the ticker only; the other counts every class of the company, in
#     shares of this ticker. Alphabet has three classes: GOOGL alone is 5.9 billion
#     shares, the whole company 12.3 billion. Price x the first count gave a market cap
#     of 48% of the real one, and profit / the first count an EPS of about double.
#     So the count of the whole company comes first. For a company with one class of
#     shares the two counts are the same number.
def share_count(company: Company) -> int | None:
    if company.shares_all_classes:
        return company.shares_all_classes
    return company.shares_outstanding


#     The note for a company where the two counts differ by more than 1%
SHARE_CLASS_LIMIT_PCT = Decimal("1")


def share_classes_note(company: Company) -> str | None:
    whole = company.shares_all_classes
    one_class = company.shares_outstanding
    if not whole or not one_class:
        return None
    if is_near(Decimal(whole), Decimal(one_class), SHARE_CLASS_LIMIT_PCT):
        return None
    return (
        f"The market data counts {whole:,} shares for the whole company (every class of "
        f"shares, in shares of this ticker) and {one_class:,} for the class behind this "
        "ticker alone. Market cap and the estimated EPS use the count for the whole company."
    )


#     A check of the count of the whole company. It is only made when the two counts
#     differ, because only then one was chosen over the other.
#     The statements divide the profit by a share count of their own: net income / EPS
#     of the same year. Of 60 real companies with two counts, the count of the whole
#     company is within 10% of that number for 56 (Alphabet 101.5%, Petrobras 99.8%) and
#     more than 25% away for one: Fox (131.8%), where it is also 35% above the share
#     count of the balance sheet. There the market data does not agree with itself. We
#     cannot say which number is right, so the reader is told (see
#     architecture/summary.md).
SHARE_COUNT_LIMIT_PCT = Decimal("25")
#     an EPS smaller than this is printed too roughly to divide by: 0.02 may stand for
#     0.015 or for 0.025
MIN_EPS_FOR_COUNT = Decimal("0.10")


def share_count_warning(company: Company, records) -> str | None:
    # one class of shares: no count was chosen, so there is nothing to check
    if share_classes_note(company) is None:
        return None
    whole = Decimal(company.shares_all_classes)

    # the newest year that has a profit and an EPS
    periods = ratio_service.group_by_period(records)
    for period_end in sorted(periods, reverse=True):
        net_income = periods[period_end].get("net_income")
        eps = periods[period_end].get("eps_basic")
        if net_income is None or eps is None:
            continue
        if abs(eps) < MIN_EPS_FOR_COUNT:
            return None
        # the share count the statements themselves divide by
        own_count = net_income / eps
        # a profit with a negative EPS (or the other way round) gives no count
        if own_count <= 0:
            return None
        if is_near(whole, own_count, SHARE_COUNT_LIMIT_PCT):
            return None
        return (
            f"The market data counts {company.shares_all_classes:,} shares for the whole "
            "company, but its statements divide the profit by another number: net income "
            f"/ EPS of the year ended {period_end} gives {own_count:,.0f} shares. Market "
            "cap and the estimated EPS are counted on the first number and may be off."
        )
    return None


#    Where the yearly numbers of a summary come from
@dataclass
class FinancialsInfo:
    source: str
    # only set when the numbers come from an uploaded file
    filename: str | None
    uploaded_at: datetime | None
    # items the file did not have, filled in from the market data
    filled_from_market: list[str]
    # things the reader must know, for example "the two sources define debt differently"
    notes: list[str]
    # numbers read from the uploaded annual report, for example
    # "payables (year ended 2026-03-31): Annual report (uploaded), page 201"
    annual_report_sources: list[str] = field(default_factory=list)


#    Helper: the share count of the newest year that has one (None when no year has it)
def newest_share_count(records) -> int | None:
    newest = None
    for record in records:
        if record.item == "shares" and (newest is None or record.period_end > newest.period_end):
            newest = record
    if newest is None:
        return None
    return int(newest.value)


#    Helper: the end date of the newest quarter in a list (date.min for an empty list)
def newest_quarter(quarterly) -> date:
    return max((record.period_end for record in quarterly), default=date.min)


#    Add the numbers that were read from the organization's annual report.
#    The annual report is the company's own official file, so its number replaces
#    a number for the same item and year from any other source.
#    Returns the new list and one source line per number.
def add_annual_report_values(records, annual_values) -> tuple[list, list[str]]:
    # every number we already have, by item and year
    merged = {}
    for record in records:
        merged[(record.item, record.period_end)] = record

    sources = []
    for value in annual_values:
        # the page number goes into the source, so the reader can check it
        source = f"Annual report (uploaded), page {value.page_number}"
        merged[(value.item, value.period_end)] = financial_merge_service.MergedValue(
            item=value.item,
            period_end=value.period_end,
            value=value.value,
            source=source,
        )
        sources.append(f"{value.item} (year ended {value.period_end}): {source}")

    return list(merged.values()), sorted(sources)


# 6. Build the summary of one company: profile + valuation + yearly ratios.
#    With an organization_id, numbers uploaded by that organization come first.
def get_company_summary(db: Session, ticker: str, organization_id: int | None = None) -> dict:
    company = get_company(db, ticker)
    records = company_repository.get_financial_records(db, company.id)

    # 6a. the normal case: market data only
    financials = FinancialsInfo(
        source=company.source, filename=None, uploaded_at=None, filled_from_market=[], notes=[]
    )

    # 6b. look for an upload of this organization (never of another one)
    upload = None
    if organization_id is not None:
        upload = financial_upload_repository.get_upload(db, organization_id, company.id)

    #     the numbers read from this organization's annual report (never of another one)
    annual_values = []
    if organization_id is not None:
        annual_values = annual_report_repository.get_values(db, organization_id, company.id)

    #     the shareholding pattern read from this organization's annual report
    #     (never of another one), the newest date first
    shareholding = []
    if organization_id is not None:
        shareholding = shareholding_service.tables_from_rows(
            shareholding_repository.get_rows(db, organization_id, company.id)
        )

    # 6c. the file's numbers first, market data only for the gaps
    #     the quarters of the market data; a file with newer quarters replaces them below
    quarterly = company_repository.get_quarterly_records(db, company.id)
    quarterly_source = company.source

    #     statements in another currency than the share price (see 5b), unless the
    #     label of the market data is proven wrong (see 5d): then the statements are in
    #     the currency of the share price, and nothing below treats the company specially
    mixed = currencies_differ(company)
    label_set_aside = mixed and reads_as_price_currency(company, records, quarterly)
    if label_set_aside:
        mixed = False
    warnings = []
    #     the market statements in the other currency, kept for one thing only: the
    #     check of the uploaded file (see 5f)
    market_in_other_currency = []
    if mixed and upload is not None:
        # the uploaded file is in the currency of the share price; the market
        # statements are not, so none of them is used
        market_in_other_currency = records
        records = []
        quarterly = []
    if mixed and upload is None and annual_values:
        # the annual report is in the currency of the share price too: left out
        annual_values = []
        financials.notes.append(annual_report_left_out_note(company))

    if upload is not None:
        saved = financial_upload_repository.get_records(db, upload.id)
        # the quarters are kept apart: they are only for the trailing P/E. Mixed into the
        # yearly numbers, every quarter end would look like one more year.
        file_quarters = [record for record in saved if record.statement == QUARTER_STATEMENT]
        # the file is the trusted source, so it wins unless the market data has a newer
        # quarter (an old upload must not make the trailing P/E old)
        if file_quarters and newest_quarter(file_quarters) >= newest_quarter(quarterly):
            quarterly = file_quarters
            quarterly_source = upload.source
        uploaded = [record for record in saved if record.statement != QUARTER_STATEMENT]
        # compare the sales of both sources BEFORE merging: after it, only the file's is
        # left. Market statements in another currency are converted first (see 5f).
        if mixed:
            notes = other_currency_sales_notes(db, company, uploaded, market_in_other_currency)
        else:
            notes = financial_merge_service.sales_notes(uploaded, records)
        # debt and receivables are only compared when the file passed the check above: if
        # the file may belong to another company, "they define it differently" would be a
        # wrong reason. For a lender they are not compared at all (see 6d), and not when
        # the market statements are in another currency: a balance sheet number would
        # need the rate of the last day of the year, not the average.
        if not mixed and not notes and not is_lender(company, uploaded):
            notes += financial_merge_service.debt_notes(uploaded, records, annual_values)
            notes += financial_merge_service.receivables_notes(uploaded, records)
        records = financial_merge_service.merge_records(uploaded, upload.source, records)

        # which items of the file's years came from the market data
        file_years = {record.period_end for record in uploaded}
        filled = set()
        for record in records:
            if record.source != upload.source and record.period_end in file_years:
                filled.add(record.item)

        financials = FinancialsInfo(
            source=upload.source,
            filename=upload.filename,
            uploaded_at=upload.created_at,
            filled_from_market=sorted(filled),
            notes=notes,
        )
        if mixed:
            financials.notes.append(market_statements_left_out_note(company))

    # 6c-2. the annual report numbers come in after the merge, so the ratios below
    #       can use them.
    records, financials.annual_report_sources = add_annual_report_values(
        records, annual_values
    )

    # 6d. the ratios; for a lender the ones without meaning are taken out, with a note
    years = ratio_service.calculate_year_ratios(records)
    lender = is_lender(company, records)
    if lender:
        ratio_service.hide_ratios_not_for_lenders(years)
        financials.notes.append(LENDER_NOTE)

    #     working capital days that were left out because of short-term investments:
    #     the reader is told why (a lender has its own note for all hidden ratios)
    note = working_capital_days_note(years)
    if note is not None and not lender:
        financials.notes.append(note)

    # 6e. the number of shares. The live count of the market data comes first: the count
    #     of the whole company, every class of shares (see 5g). For some companies the
    #     market data has none; then the count of the newest balance sheet is used, so
    #     market cap and estimated EPS are not lost.
    shares = share_count(company)
    if not shares:
        shares = newest_share_count(records)
    #     two counts that differ: the reader is told which one is used, and warned when
    #     the statements do not fit it
    note = share_classes_note(company)
    if note is not None:
        financials.notes.append(note)
    warning = share_count_warning(company, records)
    if warning is not None:
        warnings.append(warning)

    #     statements in another currency than the share price (and no uploaded file,
    #     which is in the price currency): the EPS is converted before it is divided
    #     into the price (see 5b)
    rate = None
    #     why the EPS was not converted; None when it was, or when there is one currency
    problem = None
    if mixed and upload is None:
        rate = rate_of(company)
        if rate is None:
            problem = NO_RATE
    eps_rate = Decimal("1")
    if rate is not None:
        eps_rate = rate.rate

    valuation = ratio_service.calculate_valuation(
        company.price, shares, records, quarterly, eps_rate
    )
    # say where the trailing number comes from, but only when there is one
    if valuation.trailing_eps is not None:
        valuation.trailing_source = quarterly_source

    #     a share price in pence gives a market cap in pence: shown in pounds (see 5e)
    valuation.market_cap = in_main_currency(valuation.market_cap, company.currency)
    valuation.market_cap_currency = main_currency(company.currency)

    #     the converted P/E must fit the P/E the market data states itself (see 5c);
    #     when it does not, the rate is dropped and no P/E is shown
    if rate is not None:
        problem = conversion_problem(valuation, company.market_trailing_pe)
        if problem is not None:
            rate = None

    # 6f. the currency of the statement amounts, and the two checks of the data.
    #     With an uploaded file every number is in the currency of the share price.
    statement_currency = company.currency
    if mixed and upload is None:
        statement_currency = company.financial_currency
        if rate is None:
            # price and EPS are in two currencies and the EPS was not converted:
            # no P/E (see 5b), and the note says why
            valuation.pe = None
            valuation.trailing_pe = None
            warnings.append(currency_warning(company, problem))
        else:
            # the reader is told which rate was used, and that it is today's rate
            warnings.append(converted_note(company, rate))
    else:
        if label_set_aside:
            warnings.append(wrong_label_note(company))
        warning = equity_warning(company, records)
        if warning is not None:
            warnings.append(warning)
    financials.notes += warnings

    return {
        "company": company,
        "valuation": valuation,
        "shares": shares,
        "years": years,
        "financials": financials,
        "is_lender": lender,
        # (item, year end) -> the page of the uploaded annual report the number is on
        "annual_report_pages": {
            (value.item, value.period_end): value.page_number for value in annual_values
        },
        # the currency of revenue, profit, EPS and every other statement amount
        "statement_currency": statement_currency,
        # the rate the EPS was converted with for P/E and the grid; None when the
        # statements and the share price are in one currency, or when the EPS was
        # not converted
        "exchange_rate": rate,
        # two currencies and no conversion: the reason, in words for the reader
        "no_conversion_reason": problem,
        # what the reader must know about the data itself; also part of financials.notes.
        # The peer table shows them next to the company.
        "warnings": warnings,
        # who holds the shares, as the uploaded annual report prints it; [] when
        # no table was read
        "shareholding": shareholding,
    }

# 7. Find companies by name
def search_companies(query: str) -> list[market_data_client.CompanyMatch]:
    return market_data_client.search_companies(query.strip())