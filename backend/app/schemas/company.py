# 1. Imports
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


# 2. Company profile and price
class CompanyInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    name: str
    exchange: str | None
    currency: str | None
    sector: str | None
    industry: str | None
    price: Decimal | None
    price_time: datetime | None
    shares_outstanding: int | None
    week52_high: Decimal | None
    week52_low: Decimal | None
    source: str
    fetched_at: datetime


# 3. Ratios that depend on the share price
class ValuationInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    market_cap: Decimal | None
    eps: Decimal | None
    eps_period_end: date | None
    pe: Decimal | None


# 4. Ratios of one year
class YearRatiosInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    period_end: date
    revenue: Decimal | None
    ebitda: Decimal | None
    net_income: Decimal | None
    free_cash_flow: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None


# 5. The full answer of GET /companies/{ticker}/summary
class CompanySummary(BaseModel):
    company: CompanyInfo
    valuation: ValuationInfo
    years: list[YearRatiosInfo]


# 6. One result of GET /companies/search
class CompanyMatchInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    name: str
    exchange: str | None