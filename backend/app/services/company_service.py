# 1. Imports
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.integrations import market_data_client
from app.models.company import Company
from app.repositories import company_repository
from app.services import ratio_service

# 2. How long saved data stays fresh before we ask Yahoo again
CACHE_HOURS = 24


# 3. Is the saved data still fresh?
def is_fresh(company: Company) -> bool:
    age = datetime.now(timezone.utc) - company.fetched_at
    return age < timedelta(hours=CACHE_HOURS)


# 4. Get a company: from the database if fresh, else from Yahoo (and save it)
def get_company(db: Session, ticker: str) -> Company:
    ticker = ticker.strip().upper()

    company = company_repository.get_company_by_ticker(db, ticker)
    if company is not None and is_fresh(company):
        return company

    profile = market_data_client.get_company_profile(ticker)
    values = market_data_client.get_financial_values(ticker)

    company = company_repository.save_company(db, profile)
    company_repository.replace_financial_records(
        db, company.id, profile.source, profile.fetched_at, values
    )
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