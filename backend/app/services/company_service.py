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
    financial_upload_repository,
)
from app.integrations.market_data_client import QUARTER_STATEMENT
from app.services import financial_merge_service, ratio_service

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
    "debtor days, inventory days, days payable and the cash conversion cycle are not "
    "meaningful for it and are not shown."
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
#     about 20. We do not convert currencies, so such a P/E is not calculated at all.
def currencies_differ(company: Company) -> bool:
    if not company.financial_currency or not company.currency:
        return False
    return company.financial_currency != company.currency


def currency_warning(company: Company) -> str:
    return (
        f"The financial statements of this company are in {company.financial_currency} "
        f"and its share price is in {company.currency}. P/E is not calculated and estimated "
        "EPS is not multiplied by a P/E, because that would mix two currencies. Every "
        f"amount from the statements, and the EPS, is in {company.financial_currency}."
    )


#     The same company with a file uploaded by the organization: the file is in the
#     currency of the share price, so the market statements are left out completely.
def market_statements_left_out_note(company: Company) -> str:
    return (
        f"The market data statements of this company are in {company.financial_currency}, "
        f"not in {company.currency}, so nothing was filled in from them: every yearly "
        "number comes from the uploaded file."
    )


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

    # 6c. the file's numbers first, market data only for the gaps
    #     the quarters of the market data; a file with newer quarters replaces them below
    quarterly = company_repository.get_quarterly_records(db, company.id)
    quarterly_source = company.source

    #     statements in another currency than the share price (see 5b)
    mixed = currencies_differ(company)
    warnings = []
    if mixed and upload is not None:
        # the uploaded file is in the currency of the share price; the market
        # statements are not, so none of them is used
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
        # compare the debt of both sources BEFORE merging: after it, only the file's is left
        # (not when the market statements are in another currency: there is nothing to
        # compare the file with, and the note at the end says so)
        notes = []
        if not mixed:
            notes = financial_merge_service.sales_notes(uploaded, records)
        # debt and receivables are only compared when the file passed the check above: if
        # the file may belong to another company, "they define it differently" would be a
        # wrong reason. For a lender they are not compared at all (see 6d).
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

    # 6e. the number of shares. The live count of the market data comes first. For some
    #     companies the market data has none; then the count of the newest balance sheet
    #     is used, so market cap and estimated EPS are not lost.
    shares = company.shares_outstanding
    if not shares:
        shares = newest_share_count(records)

    valuation = ratio_service.calculate_valuation(company.price, shares, records, quarterly)
    # say where the trailing number comes from, but only when there is one
    if valuation.trailing_eps is not None:
        valuation.trailing_source = quarterly_source

    # 6f. the currency of the statement amounts, and the two checks of the data.
    #     With an uploaded file every number is in the currency of the share price.
    statement_currency = company.currency
    if mixed and upload is None:
        statement_currency = company.financial_currency
        # price and EPS are in two currencies: no P/E (see 5b)
        valuation.pe = None
        valuation.trailing_pe = None
        warnings.append(currency_warning(company))
    else:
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
        # what the reader must know about the data itself; also part of financials.notes.
        # The peer table shows them next to the company.
        "warnings": warnings,
    }

# 7. Find companies by name
def search_companies(query: str) -> list[market_data_client.CompanyMatch]:
    return market_data_client.search_companies(query.strip())