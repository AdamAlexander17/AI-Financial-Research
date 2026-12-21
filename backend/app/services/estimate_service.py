# 1. Imports
import statistics
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.financial_math_service import round_two_places

# 2. We need at least this many yearly growth numbers to make an estimate
MIN_GROWTH_YEARS = 2


# 3. One scenario for the next year: the two assumptions and the numbers they give
@dataclass
class Scenario:
    name: str
    basis: str
    revenue_growth_pct: Decimal
    net_margin_pct: Decimal
    revenue: Decimal
    net_income: Decimal
    eps: Decimal | None


# 4. The estimates of one company. They are estimates, not facts.
@dataclass
class Estimates:
    method: str
    period_end: date | None
    based_on_period_end: date | None
    history_years: int
    scenarios: list[Scenario]


# 5. Helper: the same day one year later (29 February becomes 28 February)
def one_year_later(day: date) -> date:
    if day.month == 2 and day.day == 29:
        return date(day.year + 1, 2, 28)
    return date(day.year + 1, day.month, day.day)


# 6. Helper: one scenario from one growth rate and one margin
def build_scenario(
    name: str,
    basis: str,
    growth_pct: Decimal,
    margin_pct: Decimal,
    latest_revenue: Decimal,
    shares_outstanding: int | None,
) -> Scenario:
    revenue = latest_revenue * (1 + growth_pct / 100)
    net_income = revenue * margin_pct / 100

    eps = None
    if shares_outstanding:
        eps = round_two_places(net_income / shares_outstanding)

    return Scenario(
        name=name,
        basis=basis,
        revenue_growth_pct=round_two_places(growth_pct),
        net_margin_pct=round_two_places(margin_pct),
        revenue=round_two_places(revenue),
        net_income=round_two_places(net_income),
        eps=eps,
    )


# 7. Estimate the next year from the company's own history.
#    "years" is the list from ratio_service, newest year first.
def calculate_estimates(years, shares_outstanding: int | None) -> Estimates:
    nothing = Estimates(
        method="not enough history",
        period_end=None,
        based_on_period_end=None,
        history_years=len(years),
        scenarios=[],
    )
    if not years or years[0].revenue is None:
        return nothing

    # 7a. the growth rates and margins the company really had
    growth_rates = []
    margins = []
    for year in years:
        if year.revenue_growth_pct is not None:
            growth_rates.append(year.revenue_growth_pct)
        if year.net_margin_pct is not None:
            margins.append(year.net_margin_pct)
    if len(growth_rates) < MIN_GROWTH_YEARS or len(margins) < MIN_GROWTH_YEARS:
        return nothing

    # 7b. three scenarios: the worst, the middle and the best of that history
    latest = years[0]
    scenarios = [
        build_scenario(
            "bear", "lowest growth and lowest margin of the history",
            min(growth_rates), min(margins), latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "base", "median growth and median margin of the history",
            statistics.median(growth_rates), statistics.median(margins),
            latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "bull", "highest growth and highest margin of the history",
            max(growth_rates), max(margins), latest.revenue, shares_outstanding,
        ),
    ]

    return Estimates(
        method="own history: revenue growth and net margin",
        period_end=one_year_later(latest.period_end),
        based_on_period_end=latest.period_end,
        history_years=len(years),
        scenarios=scenarios,
    )