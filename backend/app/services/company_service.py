# 1. Imports
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.integrations import market_data_client
from app.models.company import Company
from app.repositories import company_repository
from app.services import ratio_service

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


# 5. Build the summary of one company: profile + valuation + yearly ratios
def get_company_summary(db: Session, ticker: str) -> dict:
    company = get_company(db, ticker)
    records = company_repository.get_financial_records(db, company.id)
    return {
        "company": company,
        "valuation": ratio_service.calculate_valuation(
            company.price, company.shares_outstanding, records
        ),
        "years": ratio_service.calculate_year_ratios(records),
    }

# 6. Find companies by name
def search_companies(query: str) -> list[market_data_client.CompanyMatch]:
    return market_data_client.search_companies(query.strip())