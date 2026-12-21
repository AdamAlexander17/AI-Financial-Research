# 1. Imports
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations import market_data_client
from app.models.company_peer import CompanyPeer
from app.services import company_service
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError, PeerMatch
from app.repositories import company_repository, peer_repository
from app.services.financial_math_service import round_two_places

# 2. An automatic peer list is used for this many days, then searched again
PEER_LIST_DAYS = 7

# An automatic list shows at most this many peers. The saved list is a little longer,
# so a peer without data can be replaced by the next one.
MAX_AUTO_PEERS = 5


# 3. One line of the comparison table: one company and its latest ratios
@dataclass
class PeerRow:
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


# 8. Helper: build one line of the table from the summary of one company
def build_row(summary: dict) -> PeerRow:
    company = summary["company"]
    valuation = summary["valuation"]

    row = PeerRow(
        ticker=company.ticker,
        name=company.name,
        period_end=None,
        price_time=company.price_time,
        source=company.source,
        market_cap=valuation.market_cap,
        pe=valuation.pe,
        revenue_growth_pct=None,
        ebitda_margin_pct=None,
        net_margin_pct=None,
        roe_pct=None,
        debt_to_equity=None,
    )

    # the latest year is the first one in the list
    if summary["years"]:
        latest = summary["years"][0]
        row.period_end = latest.period_end
        row.revenue_growth_pct = latest.revenue_growth_pct
        row.ebitda_margin_pct = latest.ebitda_margin_pct
        row.net_margin_pct = latest.net_margin_pct
        row.roe_pct = latest.roe_pct
        row.debt_to_equity = latest.debt_to_equity
    return row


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
    # 10a. the company itself; an error here stops everything
    summary = company_service.get_company_summary(db, ticker)
    company = summary["company"]
    company_row = build_row(summary)
    saved_peers = get_peer_list(db, company.id, company.ticker, organization_id)

    # 10b. one line for every peer; a peer that fails is skipped, the rest still work
    peer_rows = []
    skipped = []
    automatic = bool(saved_peers) and saved_peers[0].chosen_by == "auto"
    for saved_peer in saved_peers:
        # an automatic list stops at the limit; a list chosen by the user is shown in full
        if automatic and len(peer_rows) >= MAX_AUTO_PEERS:
            break
        try:
            peer_summary = company_service.get_company_summary(db, saved_peer.peer_ticker)
            peer_rows.append(build_row(peer_summary))
        except MarketDataError:
            skipped.append(saved_peer.peer_ticker)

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