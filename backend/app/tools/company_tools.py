# 1. Imports
import threading

from langchain_core.tools import tool
from sqlalchemy.orm import Session

from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.services import company_service, peer_service, valuation_service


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
            f"debt to equity ratio {year.debt_to_equity}"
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




# 4. Helper: one line of the peer table as text
def format_peer_row(row) -> str:
    return (
        f"{row.name} ({row.ticker}), year ended {row.period_end}: "
        f"market cap {row.market_cap}, "
        f"P/E {row.pe}, "
        f"revenue growth {row.revenue_growth_pct}%, "
        f"EBITDA margin {row.ebitda_margin_pct}%, "
        f"net margin {row.net_margin_pct}%, "
        f"ROE {row.roe_pct}%, "
        f"debt to equity ratio {row.debt_to_equity}"
    )


# 5. Turn the peer comparison into short text for the LLM
def format_peers(comparison) -> str:
    if not comparison.peers:
        return (
            f"No peers found for {comparison.company.name} ({comparison.company.ticker}). "
            "Do not name peers from memory."
        )

    median = comparison.median
    lines = [
        f"Peers chosen by: {comparison.chosen_by}, method: {comparison.method}",
        f"P/E and market cap use the share prices fetched at {comparison.company.price_time}, "
        f"source: {comparison.company.source}",
        "Growth, margins and ROE are percentages. P/E and debt to equity are ratios.",
        "None means not available.",
        "Company: " + format_peer_row(comparison.company),
    ]
    for peer in comparison.peers:
        lines.append("Peer: " + format_peer_row(peer))
    lines.append(
        f"Peer median: P/E {median.pe}, "
        f"revenue growth {median.revenue_growth_pct}%, "
        f"EBITDA margin {median.ebitda_margin_pct}%, "
        f"net margin {median.net_margin_pct}%, "
        f"ROE {median.roe_pct}%, "
        f"debt to equity ratio {median.debt_to_equity}"
    )
    if comparison.skipped:
        lines.append("Peers without data (skipped): " + ", ".join(comparison.skipped))
    return "\n".join(lines)


# 6. Turn the estimates and the valuation grid into short text for the LLM
def format_estimates(report) -> str:
    estimates = report.estimates
    if not estimates.scenarios:
        return (
            f"No estimates for {report.name} ({report.ticker}): not enough history. "
            "Do not make your own estimate."
        )

    lines = [
        f"Estimates for {report.name} ({report.ticker}), currency {report.currency}",
        f"Estimated year ends {estimates.period_end}, "
        f"based on the year ended {estimates.based_on_period_end}",
        f"Method: {estimates.method}, {estimates.history_years} years of history",
        f"Share price today: {report.price} at {report.price_time}",
        # the source gets its own line, so the LLM can copy it into the answer
        f"Source of the history and the price: {report.source}, fetched at {report.fetched_at}",
        "The estimates are calculated by this app from that history. "
        "In your answer, name this source and the fetch time.",
    ]
    for scenario in estimates.scenarios:
        lines.append(
            f"{scenario.name} ({scenario.basis}): "
            f"revenue growth {scenario.revenue_growth_pct}%, "
            f"net margin {scenario.net_margin_pct}%, "
            f"revenue {scenario.revenue}, "
            f"net income {scenario.net_income}, "
            f"EPS {scenario.eps}"
        )
    for row in report.grid:
        for cell in row.cells:
            lines.append(
                f"Grid {row.scenario} at {cell.label} {cell.pe}: "
                f"EPS x P/E = {cell.implied_price}"
            )
    lines.append(report.note)
    return "\n".join(lines)




# 7. Build the company tools for one request (they need the database session)
#    db_lock is shared by all tools: only one tool call may use the session at a time
def build_company_tools(db: Session, organization_id: int, db_lock: threading.Lock) -> list:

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


    @tool
    def get_peer_comparison(ticker: str) -> str:
        """Compare one listed company with its peers (similar companies).
        Returns the latest ratios of the company and of every peer, the median
        of the peers, and how the peers were chosen. The ticker must be a
        Yahoo Finance ticker. Only use the peers this tool returns."""
        try:
            with db_lock:
                comparison = peer_service.get_peer_comparison(db, ticker, organization_id)
        except CompanyNotFoundError:
            return f"Error: no company found for ticker {ticker}"
        except MarketDataError:
            return "Error: market data is unavailable right now"
        return format_peers(comparison)

    @tool
    def get_company_estimates(ticker: str) -> str:
        """Get the bear, base and bull estimates of one listed company for the
        next year, and a grid of estimated EPS multiplied by P/E. The numbers are
        calculated from the company's own history. They are estimates, not facts,
        and the grid is not a price target. The ticker must be a Yahoo Finance ticker."""
        try:
            with db_lock:
                report = valuation_service.get_estimate_report(db, ticker, organization_id)
        except CompanyNotFoundError:
            return f"Error: no company found for ticker {ticker}"
        except MarketDataError:
            return "Error: market data is unavailable right now"
        return format_estimates(report)

    return [search_companies, get_company_summary, get_peer_comparison, get_company_estimates]