# 1. Imports
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations.market_data_client import MarketDataError
from app.services import company_service, estimate_service, peer_service
from app.services.estimate_service import Estimates, Scenario
from app.services.financial_math_service import round_two_places

# 2. This text goes out with every grid, so nobody reads it as advice
GRID_NOTE = (
    "Arithmetic only: estimated EPS multiplied by a P/E. "
    "Not a price target and not investment advice."
)


# 3. One P/E we multiply with, and where it comes from
@dataclass
class Multiple:
    label: str
    pe: Decimal


# 4. One cell of the grid: one scenario at one P/E
@dataclass
class GridCell:
    label: str
    pe: Decimal
    implied_price: Decimal | None


# 5. One row of the grid: one scenario at every P/E
@dataclass
class GridRow:
    scenario: str
    eps: Decimal | None
    cells: list[GridCell]


# 6. The full answer: the estimates, the grid and the price they are compared with
@dataclass
class EstimateReport:
    ticker: str
    name: str
    currency: str | None
    price: Decimal | None
    price_time: datetime | None
    source: str
    # when the history and the price were fetched from the source
    fetched_at: datetime | None
    estimates: Estimates
    multiples: list[Multiple]
    grid: list[GridRow]
    note: str


# 7. Build the grid: every scenario at every P/E.
#    A cell is empty when the EPS is missing, zero or negative: a P/E means nothing there.
def calculate_grid(scenarios: list[Scenario], multiples: list[Multiple]) -> list[GridRow]:
    rows = []
    for scenario in scenarios:
        cells = []
        for multiple in multiples:
            implied_price = None
            if scenario.eps is not None and scenario.eps > 0:
                implied_price = round_two_places(scenario.eps * multiple.pe)
            cells.append(
                GridCell(label=multiple.label, pe=multiple.pe, implied_price=implied_price)
            )
        rows.append(GridRow(scenario=scenario.name, eps=scenario.eps, cells=cells))
    return rows


# 8. Estimates and valuation grid of one company
def get_estimate_report(db: Session, ticker: str, organization_id: int) -> EstimateReport:
    # 8a. the company and its estimates; an error here stops everything
    summary = company_service.get_company_summary(db, ticker)
    company = summary["company"]
    estimates = estimate_service.calculate_estimates(
        summary["years"], company.shares_outstanding
    )

    # 8b. the P/E values we know: the company's own and the median of its peers
    multiples = []
    own_pe = summary["valuation"].pe
    if own_pe is not None:
        multiples.append(Multiple(label="own current P/E", pe=own_pe))

    # the peers are extra: if they fail, the rest still works
    try:
        comparison = peer_service.get_peer_comparison(db, company.ticker, organization_id)
        if comparison.median.pe is not None:
            multiples.append(Multiple(label="peer median P/E", pe=comparison.median.pe))
    except MarketDataError:
        pass

    return EstimateReport(
        ticker=company.ticker,
        name=company.name,
        currency=company.currency,
        price=company.price,
        price_time=company.price_time,
        source=company.source,
        fetched_at=company.fetched_at,
        estimates=estimates,
        multiples=multiples,
        grid=calculate_grid(estimates.scenarios, multiples),
        note=GRID_NOTE,
    )