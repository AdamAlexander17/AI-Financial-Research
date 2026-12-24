# 1. Imports
import statistics
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.financial_math_service import round_two_places

# 2. We need at least this many yearly growth numbers to make an estimate
MIN_GROWTH_YEARS = 2

#    The margin is taken from the newest years only. Growth jumps up and down, so it needs
#    the whole history. A margin moves slowly: next year's margin is close to the margin of
#    the last few years, and far from the margin of ten years ago.
#    Checked on real files by estimating past years from the years before them: for a bank
#    the base case was 60% away from the real profit with the whole history and 33% away
#    with the last 3 years; for the two other companies it stayed about the same.
MARGIN_YEARS = 3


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


# 6. Helper: the lower quartile, the median and the upper quartile of a list.
#    A quartile cuts the sorted list at 25% and at 75%. One very bad or very good year
#    (a crash, a recovery) lies outside these two cuts, so it cannot stretch the range
#    the way the lowest and the highest value would.
def quartiles(values: list[Decimal]) -> tuple[Decimal, Decimal, Decimal]:
    low, middle, high = statistics.quantiles(values, n=4, method="inclusive")
    return low, middle, high


# 7. Helper: one scenario from one growth rate and one margin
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


# 8. Estimate the next year from the company's own history.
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

    # 8a. the growth rates and margins the company really had
    growth_rates = []
    margins = []
    for year in years:
        if year.revenue_growth_pct is not None:
            growth_rates.append(year.revenue_growth_pct)
        if year.net_margin_pct is not None:
            margins.append(year.net_margin_pct)
    # the list is newest first, so the first entries are the newest margins
    margins = margins[:MARGIN_YEARS]
    if len(growth_rates) < MIN_GROWTH_YEARS or len(margins) < MIN_GROWTH_YEARS:
        return nothing

    # 8b. three scenarios: the lower quartile, the median and the upper quartile.
    #     The single worst and best year are left out on purpose (see section 6).
    margin_basis = f"of margin in the last {len(margins)} years"
    low_growth, middle_growth, high_growth = quartiles(growth_rates)
    low_margin, middle_margin, high_margin = quartiles(margins)
    latest = years[0]
    scenarios = [
        build_scenario(
            "bear", "25th percentile of growth in the history and " + margin_basis,
            low_growth, low_margin, latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "base", "median of growth in the history and " + margin_basis,
            middle_growth, middle_margin, latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "bull", "75th percentile of growth in the history and " + margin_basis,
            high_growth, high_margin, latest.revenue, shares_outstanding,
        ),
    ]

    return Estimates(
        method="own history: revenue growth of all years, net margin of the newest years",
        period_end=one_year_later(latest.period_end),
        based_on_period_end=latest.period_end,
        history_years=len(years),
        scenarios=scenarios,
    )


# 9. A second set of estimates: the growth comes from the peers, the margin stays the
#    company's own. One company's history shows only what happened to that company; the
#    growth of several peers put into one list ("pooled") shows what the industry did.
#    "peer_growth_rates" is that list: every yearly growth figure of every peer.
MIN_PEER_GROWTH_FIGURES = 6


def calculate_peer_estimates(
    years, shares_outstanding: int | None, peer_growth_rates: list[Decimal], peer_count: int
) -> Estimates:
    nothing = Estimates(
        method="not enough peer history",
        period_end=None,
        based_on_period_end=None,
        history_years=len(years),
        scenarios=[],
    )
    if not years or years[0].revenue is None:
        return nothing

    # 9a. the company's own newest margins, the same way as in section 8
    margins = [year.net_margin_pct for year in years if year.net_margin_pct is not None]
    margins = margins[:MARGIN_YEARS]
    if len(margins) < MIN_GROWTH_YEARS:
        return nothing

    # 9b. too few growth figures say nothing about an industry: no estimate, never a guess
    if len(peer_growth_rates) < MIN_PEER_GROWTH_FIGURES:
        return nothing

    # 9c. the same three cuts as in section 8, on the pooled list
    low_growth, middle_growth, high_growth = quartiles(peer_growth_rates)
    low_margin, middle_margin, high_margin = quartiles(margins)
    latest = years[0]
    margin_basis = f"of own margin in the last {len(margins)} years"
    scenarios = [
        build_scenario(
            "bear", "25th percentile of peer growth and " + margin_basis,
            low_growth, low_margin, latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "base", "median of peer growth and " + margin_basis,
            middle_growth, middle_margin, latest.revenue, shares_outstanding,
        ),
        build_scenario(
            "bull", "75th percentile of peer growth and " + margin_basis,
            high_growth, high_margin, latest.revenue, shares_outstanding,
        ),
    ]

    return Estimates(
        method=(
            f"peer growth: {len(peer_growth_rates)} yearly revenue growth figures "
            f"of {peer_count} peers, net margin of the company's own newest years"
        ),
        period_end=one_year_later(latest.period_end),
        based_on_period_end=latest.period_end,
        history_years=len(years),
        scenarios=scenarios,
    )
