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
#    The price is NOT cached: it is fetched on every request.
CACHE_HOURS = 24


# 3. Are the saved financial statements still fresh?
def statements_are_fresh(company: Company | None) -> bool:
    if company is None or company.financials_fetched_at is None:
        return False
    age = datetime.now(timezone.utc) - company.financials_fetched_at
    return age < timedelta(hours=CACHE_HOURS)


# 4. Get a company: fresh price every time, statements from the database when fresh
def get_company(db: Session, ticker: str) -> Company:
    ticker = ticker.strip().upper()

    # 4a. The profile and the price always come fresh from Yahoo
    profile = market_data_client.get_company_profile(ticker)

    # 4b. Check the saved statements BEFORE saving the new profile
    saved = company_repository.get_company_by_ticker(db, ticker)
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
        notes = financial_merge_service.sales_notes(uploaded, records)
        # debt and receivables are only compared when the file passed the check above: if
        # the file may belong to another company, "they define it differently" would be a
        # wrong reason. For a lender they are not compared at all (see 6d).
        if not notes and not is_lender(company, uploaded):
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

    return {
        "company": company,
        "valuation": valuation,
        "shares": shares,
        "years": years,
        "financials": financials,
        "is_lender": lender,
    }

# 7. Find companies by name
def search_companies(query: str) -> list[market_data_client.CompanyMatch]:
    return market_data_client.search_companies(query.strip())