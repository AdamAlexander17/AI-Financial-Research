# 1. Imports
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.integrations.market_data_client import (
    QUARTER_STATEMENT,
    CompanyProfile,
    FinancialValue,
)
from app.models.company import Company
from app.models.financial_record import FinancialRecord


# 2. Find one company by its ticker
def get_company_by_ticker(db: Session, ticker: str) -> Company | None:
    return db.scalar(select(Company).where(Company.ticker == ticker))


# 2b. Find one company by its id
def get_company_by_id(db: Session, company_id: int) -> Company | None:
    return db.get(Company, company_id)


# 3. Save a profile: update the row if the company exists, else create it
def save_company(db: Session, profile: CompanyProfile) -> Company:
    company = get_company_by_ticker(db, profile.ticker)
    if company is None:
        company = Company(ticker=profile.ticker)
        db.add(company)

    company.name = profile.name
    company.exchange = profile.exchange
    company.currency = profile.currency
    company.sector = profile.sector
    company.industry = profile.industry
    company.country = profile.country
    company.price = profile.price
    company.price_time = profile.price_time
    company.shares_outstanding = profile.shares_outstanding
    company.shares_all_classes = profile.shares_all_classes
    company.week52_high = profile.week52_high
    company.week52_low = profile.week52_low
    company.financial_currency = profile.financial_currency
    company.book_value_per_share = profile.book_value_per_share
    company.market_trailing_pe = profile.market_trailing_pe
    company.market_trailing_revenue = profile.market_trailing_revenue
    company.source = profile.source
    company.fetched_at = profile.fetched_at

    db.flush()
    return company


# 4. Replace all financial records of one company that came from one source
def replace_financial_records(
    db: Session,
    company_id: int,
    source: str,
    fetched_at: datetime,
    values: list[FinancialValue],
) -> None:
    db.execute(
        delete(FinancialRecord).where(
            FinancialRecord.company_id == company_id,
            FinancialRecord.source == source,
        )
    )
    for value in values:
        db.add(
            FinancialRecord(
                company_id=company_id,
                statement=value.statement,
                item=value.item,
                period_end=value.period_end,
                value=value.value,
                source=source,
                fetched_at=fetched_at,
            )
        )
    db.flush()


# 5. Get the yearly financial records of one company, newest period first.
#    The quarters are left out: a quarter ends on a date like a year does, so mixed in
#    here every quarter would look like one more year.
def get_financial_records(db: Session, company_id: int) -> list[FinancialRecord]:
    rows = db.scalars(
        select(FinancialRecord)
        .where(
            FinancialRecord.company_id == company_id,
            FinancialRecord.statement != QUARTER_STATEMENT,
        )
        .order_by(FinancialRecord.period_end.desc(), FinancialRecord.item)
    ).all()
    return list(rows)


#    Get only the quarters of one company (for the trailing P/E)
def get_quarterly_records(db: Session, company_id: int) -> list[FinancialRecord]:
    rows = db.scalars(
        select(FinancialRecord)
        .where(
            FinancialRecord.company_id == company_id,
            FinancialRecord.statement == QUARTER_STATEMENT,
        )
        .order_by(FinancialRecord.period_end.desc(), FinancialRecord.item)
    ).all()
    return list(rows)