# 1. Imports
import threading

from langchain_core.tools import tool
from sqlalchemy.orm import Session

from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.services import company_service


# 2. Turn the summary into short text for the LLM
def format_summary(summary: dict) -> str:
    company = summary["company"]
    valuation = summary["valuation"]

    lines = [
        f"Company: {company.name} ({company.ticker})",
        f"Sector: {company.sector}, industry: {company.industry}",
        f"Currency: {company.currency}",
        f"Share price: {company.price} at {company.price_time}",
        f"52 week high: {company.week52_high}, low: {company.week52_low}",
        f"Market cap: {valuation.market_cap}",
        f"P/E: {valuation.pe} (EPS {valuation.eps}, year ended {valuation.eps_period_end})",
        f"Source: {company.source}, fetched at {company.fetched_at}",
        "Yearly numbers (None means not available):",
    ]
    for year in summary["years"]:
        lines.append(
            f"Year ended {year.period_end}: "
            f"revenue {year.revenue}, "
            f"EBITDA {year.ebitda}, "
            f"net income {year.net_income}, "
            f"free cash flow {year.free_cash_flow}, "
            f"revenue growth {year.revenue_growth_pct}%, "
            f"EBITDA margin {year.ebitda_margin_pct}%, "
            f"net margin {year.net_margin_pct}%, "
            f"ROE {year.roe_pct}%, "
            f"debt to equity {year.debt_to_equity}"
        )
    return "\n".join(lines)


# 3. Tool: find the ticker of a company by its name (no database needed)
@tool
def search_companies(name: str) -> str:
    """Find the Yahoo Finance ticker of a listed company by its name.
    Use this first when the user gives a company name and not a ticker.
    Returns one line per match: ticker, company name and exchange."""
    try:
        matches = company_service.search_companies(name)
    except MarketDataError:
        return "Error: market data is unavailable right now"
    if not matches:
        return f"No listed company found for {name}"

    lines = []
    for match in matches:
        lines.append(f"{match.ticker}: {match.name} ({match.exchange})")
    return "\n".join(lines)


# 3. Build the company tools for one request (they need the database session)
def build_company_tools(db: Session) -> list:
    # only one tool call may use the database session at a time
    db_lock = threading.Lock()

    @tool
    def get_company_summary(ticker: str) -> str:
        """Get the profile, share price, valuation and yearly financial ratios
        of one listed company. The ticker must be a Yahoo Finance ticker.
        Indian companies end with .NS (NSE) or .BO (BSE), for example JAMNAAUTO.NS.
        US companies have no ending, for example AAPL.
        If you only know the company name, call search_companies first."""
        try:
            with db_lock:
                summary = company_service.get_company_summary(db, ticker)
        except CompanyNotFoundError:
            return f"Error: no company found for ticker {ticker}"
        except MarketDataError:
            return "Error: market data is unavailable right now"
        return format_summary(summary)

    return [search_companies, get_company_summary]