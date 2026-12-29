# 1. Imports
import statistics
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations import market_data_client
from app.models.company_peer import CompanyPeer
from app.services import company_service
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError, PeerMatch
from app.repositories import company_repository, financial_upload_repository, peer_repository
from app.services.financial_math_service import round_two_places

# 2. An automatic peer list is used for this many days, then searched again
PEER_LIST_DAYS = 7

# An automatic list shows at most this many peers. The saved list is a little longer,
# so a peer without data can be replaced by the next one.
MAX_AUTO_PEERS = 5

# Every row of the table uses market data, also when the organization uploaded a file
# for one of the companies. A file and the market data do not count debt the same way,
# so mixing them would compare numbers that are not calculated alike.
COMPARISON_BASIS = (
    "Every company in this table uses market data, so all ratios are calculated "
    "the same way. An uploaded file is not used here; it is used in the company summary."
)


# 3. One line of the comparison table: one company and its latest ratios
@dataclass
class PeerRow:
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
    # the currency of the market cap, so it can be written in the right unit
    currency: str | None = None
    # what the reader must know about this company's data, for example "statements in
    # USD, share price in INR: no P/E" (written by company_service)
    warnings: list[str] = field(default_factory=list)
    # the exchange rate the EPS was converted with for the P/E of this row; None for a
    # company with one currency (company_service.RateUsed)
    exchange_rate: object | None = None
    # where the average exchange rates come from, when the revenue growth was turned
    # into the currency of the share price with them (see 8b); None when it was not
    growth_rate_source: str | None = None


# 4. The middle value of the peers for every ratio
@dataclass
class PeerMedian:
    pe: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None


# 5. The full comparison: the company, its peers and how the peers were chosen
@dataclass
class PeerComparison:
    chosen_by: str
    method: str
    company: PeerRow
    peers: list[PeerRow]
    median: PeerMedian
    skipped: list[str]
    # one sentence that says which numbers the table is built from
    basis: str
    # the yearly ratios of every peer (market data), kept for the pooled growth:
    # peer ticker -> list of years. Not part of the answer of the peers route.
    peer_years: dict | None = None


# 6. Helper: is the saved automatic list still new enough?
def list_is_fresh(rows: list[CompanyPeer]) -> bool:
    if not rows:
        return False
    age = datetime.now(timezone.utc) - rows[0].created_at
    return age < timedelta(days=PEER_LIST_DAYS)


# 7. Get the peer list of one company.
#    Order: the organization's own list, then a fresh saved list, then a new search.
def get_peer_list(
    db: Session, company_id: int, ticker: str, organization_id: int
) -> list[CompanyPeer]:
    # 7a. a list this organization chose itself always wins
    own = peer_repository.get_peers(db, company_id, organization_id)
    if own:
        return own

    # 7b. the saved automatic list, if it is still new enough
    saved = peer_repository.get_peers(db, company_id, None)
    if list_is_fresh(saved):
        return saved

    # 7c. a new search; if it fails or finds nothing, the old list is better than no list
    try:
        found = market_data_client.find_peers(ticker)
    except MarketDataError:
        return saved
    if not found.peers:
        return saved

    peer_repository.replace_peers(db, company_id, None, "auto", found.method, found.peers)
    db.commit()
    return peer_repository.get_peers(db, company_id, None)


# 8. Helper: build one line of the table from the summary of one company.
#    years: the yearly ratios to use (see 8b); the ones of the summary when not given
def build_row(summary: dict, years: list | None = None) -> PeerRow:
    company = summary["company"]
    valuation = summary["valuation"]
    if years is None:
        years = summary["years"]

    row = PeerRow(
        ticker=company.ticker,
        name=company.name,
        period_end=None,
        price_time=company.price_time,
        source=company.source,
        financials_source=summary["financials"].source,
        market_cap=valuation.market_cap,
        pe=valuation.pe,
        revenue_growth_pct=None,
        ebitda_margin_pct=None,
        net_margin_pct=None,
        roe_pct=None,
        debt_to_equity=None,
        # the currency of the market cap (pounds for a share priced in pence)
        currency=valuation.market_cap_currency,
        warnings=list(summary.get("warnings", [])),
        exchange_rate=summary.get("exchange_rate"),
    )

    # the latest year is the first one in the list
    if years:
        latest = years[0]
        row.period_end = latest.period_end
        row.revenue_growth_pct = latest.revenue_growth_pct
        row.ebitda_margin_pct = latest.ebitda_margin_pct
        row.net_margin_pct = latest.net_margin_pct
        row.roe_pct = latest.roe_pct
        row.debt_to_equity = latest.debt_to_equity
    return row


# 8b. Revenue growth of a company whose statements are in another currency than its
#     share price. A growth figure is not free of its currency. A real case: the sales
#     of Infosys grew 4.57% in USD and 9.61% in INR in the year to March 2026, because
#     the rupee fell. Its peers report in INR, and next to them the report said that
#     Infosys grew slower than the peer median of 7.22%. In INR it grew faster.
#     So for this table, and for the pooled growth of the peers (see 14), the growth
#     is turned into the currency of the share price:
#         (1 + growth) x average rate of the year / average rate of the year before - 1
#     The average rates are the ones of company_service 5f: fetched once and saved.
#     This is close, not exact (9.27% for the case above), and the table says that it
#     was converted. A growth without both rates is left out: a figure in another
#     currency is never shown as if it could be compared.
#     Margins, ROE and debt to equity divide two numbers of the same year and the
#     same currency, so they need no conversion.
def in_two_currencies(summary: dict) -> bool:
    return summary["statement_currency"] != summary["company"].currency


def growth_note(company, converted: bool) -> str:
    statement_currency = company.financial_currency
    price_currency = company_service.main_currency(company.currency)
    if converted:
        return (
            f"The revenue growth of this company is shown in {price_currency}: its "
            f"{statement_currency} revenue grew at another rate, and the growth was "
            "converted with the average exchange rates of the two years."
        )
    return (
        f"The revenue growth of this company is measured in {statement_currency} and "
        f"could not be converted into {price_currency}, so it is left out."
    )


#     The yearly ratios of one company for the comparison: the same as in its summary,
#     with the growth in the currency of the share price.
def years_for_comparison(db: Session, summary: dict) -> list:
    years = summary["years"]
    if not in_two_currencies(summary):
        return years

    year_ends = [year.period_end for year in years]
    rates = company_service.average_rates(db, summary["company"], year_ends, fetch=True)

    converted = []
    for position, year in enumerate(years):
        growth = None
        # the year before is the next one in the list (newest first)
        if year.revenue_growth_pct is not None and position + 1 < len(years):
            rate = rates.get(year.period_end)
            rate_before = rates.get(years[position + 1].period_end)
            if rate is not None and rate_before is not None:
                factor = (1 + year.revenue_growth_pct / 100) * rate / rate_before
                growth = round_two_places((factor - 1) * 100)
        converted.append(replace(year, revenue_growth_pct=growth))
    return converted


#     One line of the table with that growth, and the yearly ratios it was built from.
#     The line says what was done with the growth.
def comparison_row(db: Session, summary: dict) -> tuple[PeerRow, list]:
    years = years_for_comparison(db, summary)
    row = build_row(summary, years)

    # a company without a growth figure of its own (one year of numbers) needs no note
    own_growth = None
    if summary["years"]:
        own_growth = summary["years"][0].revenue_growth_pct
    if in_two_currencies(summary) and own_growth is not None:
        converted = row.revenue_growth_pct is not None
        if converted:
            row.growth_rate_source = market_data_client.AVERAGE_RATE_SOURCE
        row.warnings.append(growth_note(summary["company"], converted))
    return row, years


# 9. Helper: the middle value of one ratio; missing values are left out, not counted as zero
def median_of(rows: list[PeerRow], field: str) -> Decimal | None:
    values = []
    for row in rows:
        value = getattr(row, field)
        if value is not None:
            values.append(value)
    if not values:
        return None
    return round_two_places(statistics.median(values))


# 10. Compare one company with its peers
def get_peer_comparison(db: Session, ticker: str, organization_id: int) -> PeerComparison:
    # 10a. the company itself; an error here stops everything.
    #      No organization is passed on purpose: market data only, see COMPARISON_BASIS
    summary = company_service.get_company_summary(db, ticker)
    company = summary["company"]
    company_row, _ = comparison_row(db, summary)
    saved_peers = get_peer_list(db, company.id, company.ticker, organization_id)

    # 10b. one line for every peer; a peer that fails is skipped, the rest still work
    peer_rows = []
    peer_years = {}
    skipped = []
    automatic = bool(saved_peers) and saved_peers[0].chosen_by == "auto"
    for saved_peer in saved_peers:
        # an automatic list stops at the limit; a list chosen by the user is shown in full
        if automatic and len(peer_rows) >= MAX_AUTO_PEERS:
            break
        try:
            peer_summary = company_service.get_company_summary(db, saved_peer.peer_ticker)
            peer_row, years = comparison_row(db, peer_summary)
            peer_rows.append(peer_row)
            peer_years[peer_summary["company"].ticker] = years
        except MarketDataError:
            skipped.append(saved_peer.peer_ticker)

    #      average exchange rates that were fetched for a growth are kept (see 8b)
    db.commit()

    # 10c. the median of every ratio
    median = PeerMedian(
        pe=median_of(peer_rows, "pe"),
        revenue_growth_pct=median_of(peer_rows, "revenue_growth_pct"),
        ebitda_margin_pct=median_of(peer_rows, "ebitda_margin_pct"),
        net_margin_pct=median_of(peer_rows, "net_margin_pct"),
        roe_pct=median_of(peer_rows, "roe_pct"),
        debt_to_equity=median_of(peer_rows, "debt_to_equity"),
    )

    # 10d. how the list was chosen
    chosen_by = "auto"
    method = "none"
    if saved_peers:
        chosen_by = saved_peers[0].chosen_by
        method = saved_peers[0].method

    return PeerComparison(
        chosen_by=chosen_by,
        method=method,
        company=company_row,
        peers=peer_rows,
        median=median,
        skipped=skipped,
        basis=COMPARISON_BASIS,
        peer_years=peer_years,
    )




# 11. Settings and error for a list chosen by the user
USER_METHOD = "chosen by the user"


class PeerListError(Exception):
    pass


# 12. Save the peer list an organization chose itself. Every ticker must be a real company.
def set_user_peers(
    db: Session, ticker: str, organization_id: int, peer_tickers: list[str]
) -> None:
    company = company_service.get_company(db, ticker)

    peers = []
    seen = []
    for peer_ticker in peer_tickers:
        peer_ticker = peer_ticker.strip().upper()
        if peer_ticker == company.ticker:
            raise PeerListError("A company cannot be its own peer")
        if peer_ticker in seen:
            continue
        seen.append(peer_ticker)

        try:
            peer = company_service.get_company(db, peer_ticker)
        except CompanyNotFoundError:
            raise PeerListError(f"No company found for ticker {peer_ticker}")
        peers.append(PeerMatch(ticker=peer.ticker, name=peer.name, market_cap=None))

    peer_repository.replace_peers(db, company.id, organization_id, "user", USER_METHOD, peers)
    db.commit()


# 13. Remove the organization's own list: the automatic list is used again
def clear_user_peers(db: Session, ticker: str, organization_id: int) -> None:
    company = company_repository.get_company_by_ticker(db, ticker.strip().upper())
    if company is None:
        return
    peer_repository.replace_peers(db, company.id, organization_id, "user", USER_METHOD, [])
    db.commit()


# 14. The growth of all peers in one list ("pooled"), for the peer-based estimates
@dataclass
class PeerGrowth:
    rates: list[Decimal]
    # the peers that gave at least one growth figure
    peer_count: int
    # how many of them used a file uploaded by this organization
    uploaded_count: int


#     For the growth, an uploaded file of a peer IS used (unlike the ratio table above).
#     Reason: sales are counted the same way by both sources (the upload check compares
#     them), and a file has ten years where the market data has four.
def pool_peer_growth(db: Session, comparison: PeerComparison, organization_id: int) -> PeerGrowth:
    rates = []
    peer_count = 0
    uploaded_count = 0

    for ticker, years in (comparison.peer_years or {}).items():
        # 14a. did this organization upload a file for this peer? Only our own database
        #      is asked here, so a peer without a file costs no extra outside call.
        peer = company_repository.get_company_by_ticker(db, ticker)
        upload = None
        if peer is not None:
            upload = financial_upload_repository.get_upload(db, organization_id, peer.id)
        if upload is not None:
            try:
                years = company_service.get_company_summary(db, ticker, organization_id)["years"]
                uploaded_count += 1
            except MarketDataError:
                # the market data we already have is better than nothing
                pass

        # 14b. every yearly growth figure of this peer goes into the one list
        own_rates = [y.revenue_growth_pct for y in years if y.revenue_growth_pct is not None]
        if own_rates:
            peer_count += 1
            rates += own_rates

    return PeerGrowth(rates=rates, peer_count=peer_count, uploaded_count=uploaded_count)
