# 1. Imports
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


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




# 7. One line of the peer comparison
class PeerRowInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    name: str
    period_end: date | None
    price_time: datetime | None
    source: str
    market_cap: Decimal | None
    pe: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None


# 8. The median of the peers
class PeerMedianInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pe: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None


# 9. The full answer of GET /companies/{ticker}/peers
class PeerComparisonInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chosen_by: str
    method: str
    company: PeerRowInfo
    peers: list[PeerRowInfo]
    median: PeerMedianInfo
    skipped: list[str]


# 10. The body of PUT /companies/{ticker}/peers
class PeerListUpdate(BaseModel):
    tickers: list[str] = Field(min_length=1, max_length=10)


# 11. One scenario of the estimates
class ScenarioInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    basis: str
    revenue_growth_pct: Decimal
    net_margin_pct: Decimal
    revenue: Decimal
    net_income: Decimal
    eps: Decimal | None


# 12. The estimates for the next year
class EstimatesInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    method: str
    period_end: date | None
    based_on_period_end: date | None
    history_years: int
    scenarios: list[ScenarioInfo]


# 13. One P/E used in the grid
class MultipleInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    pe: Decimal


# 14. One cell of the grid
class GridCellInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    pe: Decimal
    implied_price: Decimal | None


# 15. One row of the grid
class GridRowInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scenario: str
    eps: Decimal | None
    cells: list[GridCellInfo]


# 16. The full answer of GET /companies/{ticker}/estimates
class EstimateReportInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    name: str
    currency: str | None
    price: Decimal | None
    price_time: datetime | None
    source: str
    fetched_at: datetime | None
    estimates: EstimatesInfo
    multiples: list[MultipleInfo]
    grid: list[GridRowInfo]
    note: str