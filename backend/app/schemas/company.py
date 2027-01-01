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
    # the currency of the financial statements; it can differ from "currency" (the price)
    financial_currency: str | None = None
    # shares_outstanding is the class of shares behind this ticker; this is every class
    # of the company, counted in shares of this ticker. Market cap is counted on this.
    shares_all_classes: int | None = None


# 3. Ratios that depend on the share price
class ValuationInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    market_cap: Decimal | None
    eps: Decimal | None
    eps_period_end: date | None
    pe: Decimal | None
    trailing_eps: Decimal | None
    trailing_period_end: date | None
    trailing_pe: Decimal | None
    trailing_source: str | None
    # the currency of the market cap: the currency of the share price, except for a
    # share priced in a hundredth of a currency (London, pence), where it is the
    # currency itself (pounds)
    market_cap_currency: str | None = None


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
    debtor_days: Decimal | None
    inventory_days: Decimal | None
    days_payable: Decimal | None
    cash_conversion_cycle: Decimal | None
    # (current assets - current liabilities - cash) / sales x 365
    working_capital_days: Decimal | None = None
    roce_pct: Decimal | None
    # only when the uploaded annual report prints the profit before exceptional items
    roce_before_exceptional_pct: Decimal | None = None
    roa_pct: Decimal | None
    # the ratios of a bank, as printed in its uploaded annual report (not calculated)
    gross_npa_pct: Decimal | None = None
    net_npa_pct: Decimal | None = None
    provision_coverage_pct: Decimal | None = None
    net_interest_margin_pct: Decimal | None = None
    capital_adequacy_pct: Decimal | None = None
    cost_to_income_pct: Decimal | None = None


# 5. Where the yearly numbers come from
class FinancialsSourceInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    filename: str | None
    uploaded_at: datetime | None
    filled_from_market: list[str]
    notes: list[str]
    # one line per number that came from the uploaded annual report, with its page
    annual_report_sources: list[str] = []


#    The exchange rate that was used when the statements are in another currency
#    than the share price
class ExchangeRateInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # the currency of the statements and the EPS
    from_currency: str
    # the currency of the share price
    to_currency: str
    # how many units of to_currency one unit of from_currency is
    rate: Decimal
    # when the rate was quoted; null when the rate is a definition (pence and pounds)
    rate_time: datetime | None
    source: str


#    One row of the shareholding pattern, as read from the uploaded annual report
class ShareholdingRowInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # the name of the category exactly as the report prints it. Every company names
    # its categories in its own way. It is text from an uploaded file: show it as
    # text, never as HTML.
    category: str
    percent: Decimal
    # the percentage exactly as it is printed on the page. One exception: a cell
    # that holds only a dash or "Nil" is given as "0".
    quote: str
    # the number of shares; null when the report prints percentages only
    shares: int | None


#    The shareholding pattern of one date
class ShareholdingTableInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # the date the table is for: a year end of the company
    period_end: date
    rows: list[ShareholdingRowInfo]
    # the shares of all rows; null when the report prints percentages only
    total_shares: int | None
    # where the table comes from: the user can open the page and check
    document_id: int
    page_number: int


#    The full answer of GET /companies/{ticker}/summary
class CompanySummary(BaseModel):
    company: CompanyInfo
    valuation: ValuationInfo
    years: list[YearRatiosInfo]
    financials: FinancialsSourceInfo
    # the currency of revenue, profit, EPS and every other statement amount
    statement_currency: str | None = None
    # the rate the EPS was converted with for the P/E; null when the statements and the
    # share price are in one currency, or when no rate was available (then P/E is null)
    exchange_rate: ExchangeRateInfo | None = None
    # the shareholding pattern read from the organization's annual report, the newest
    # date first; empty when none was read
    shareholding: list[ShareholdingTableInfo] = []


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
    # where the share price comes from
    source: str
    # where the yearly numbers behind the ratios come from
    financials_source: str
    market_cap: Decimal | None
    pe: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None
    # what the reader must know about this company's data, for example why it has no P/E
    warnings: list[str] = []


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
    basis: str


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
    history_source: str
    estimates: EstimatesInfo
    multiples: list[MultipleInfo]
    grid: list[GridRowInfo]
    note: str
    # the second set: growth of the peers, margin of the company itself
    peer_estimates: EstimatesInfo | None
    peer_grid: list[GridRowInfo] | None
    peer_uploads_used: int
    # the currency of the share price and of the implied prices in the grid
    price_currency: str | None = None
    # the rate the EPS was converted with for the grid; null when nothing was converted
    exchange_rate: ExchangeRateInfo | None = None




# 17. The answer of POST /companies/{ticker}/financials
class FinancialUploadInfo(BaseModel):
    ticker: str
    filename: str
    # the name written inside the file: the user checks that it is the right company
    company_name_in_file: str
    source: str
    years: int
    first_period_end: date
    last_period_end: date
    uploaded_at: datetime
    # empty when the file agrees with the market data
    warnings: list[str]

# 18. What the user sends to POST /companies/{ticker}/annual-report-values
class AnnualReportReadRequest(BaseModel):
    # the id of an uploaded annual report (from the documents list)
    document_id: int


# 19. One number that was read from the annual report
class AnnualReportValueInfo(BaseModel):
    item: str
    period_end: date
    # in rupees; for a ratio of a bank a percentage (the unit below is then "percent")
    value: Decimal
    # where the number comes from: the user can open the page and check
    page_number: int
    # the number exactly as it is printed on the page
    quote: str
    # the unit printed on the page, for example "lakhs"; "percent" for a ratio of a bank
    unit: str


# 20. One page that was tried, and what happened
class AnnualReportPageInfo(BaseModel):
    group: str
    page_number: int
    accepted: bool
    # says why a page was refused
    reason: str


# 21. The answer of POST /companies/{ticker}/annual-report-values
class AnnualReportReadInfo(BaseModel):
    ticker: str
    document_id: int
    values: list[AnnualReportValueInfo]
    pages: list[AnnualReportPageInfo]


# 22. What the user sends to POST /companies/{ticker}/shareholding
class ShareholdingReadRequest(BaseModel):
    # the id of an uploaded annual report (from the documents list)
    document_id: int


# 23. The answer of POST /companies/{ticker}/shareholding
class ShareholdingReadInfo(BaseModel):
    ticker: str
    document_id: int
    # the tables that were saved, the newest date first; empty when no table passed
    # the checks
    tables: list[ShareholdingTableInfo]
    # every table that was found in the report, and why one was refused
    pages: list[AnnualReportPageInfo]
