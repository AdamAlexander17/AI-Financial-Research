# Tests for the estimates. Sample data only, no database and no network.
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services import estimate_service


# 1. A sample year (test data): only the fields the estimates read
@dataclass
class SampleYear:
    period_end: date
    revenue: Decimal | None
    revenue_growth_pct: Decimal | None
    net_margin_pct: Decimal | None


# 2. Four years of sample history, newest first. The oldest year has no growth number.
def sample_years():
    return [
        SampleYear(date(2026, 3, 31), Decimal("1000"), Decimal("20"), Decimal("10")),
        SampleYear(date(2025, 3, 31), Decimal("833"), Decimal("10"), Decimal("8")),
        SampleYear(date(2024, 3, 31), Decimal("757"), Decimal("5"), Decimal("12")),
        SampleYear(date(2023, 3, 31), Decimal("721"), None, Decimal("9")),
    ]


# 3. Bear, base and bull use the lowest, the median and the highest of the history
def test_three_scenarios():
    result = estimate_service.calculate_estimates(sample_years(), 100)

    assert result.method == "own history: revenue growth and net margin"
    assert result.period_end == date(2027, 3, 31)
    assert result.based_on_period_end == date(2026, 3, 31)
    assert [scenario.name for scenario in result.scenarios] == ["bear", "base", "bull"]

    bear, base, bull = result.scenarios
    # bear: growth 5%, margin 8% -> revenue 1050, profit 84, EPS 0.84
    assert bear.revenue == Decimal("1050")
    assert bear.net_income == Decimal("84")
    assert bear.eps == Decimal("0.84")
    # base: growth 10%, margin 9.5% -> revenue 1100, profit 104.5
    assert base.revenue_growth_pct == Decimal("10")
    assert base.net_margin_pct == Decimal("9.5")
    assert base.net_income == Decimal("104.5")
    # bull: growth 20%, margin 12% -> revenue 1200, profit 144
    assert bull.revenue == Decimal("1200")
    assert bull.net_income == Decimal("144")


# 4. Too little history: no estimate at all, never a guessed one
def test_not_enough_history():
    result = estimate_service.calculate_estimates(sample_years()[2:], 100)

    assert result.method == "not enough history"
    assert result.scenarios == []
    assert result.period_end is None


# 5. No years at all
def test_no_years():
    result = estimate_service.calculate_estimates([], 100)

    assert result.method == "not enough history"


# 6. The number of shares is missing: revenue and profit are estimated, EPS is not
def test_missing_shares():
    result = estimate_service.calculate_estimates(sample_years(), None)

    assert result.scenarios[1].net_income == Decimal("104.5")
    assert result.scenarios[1].eps is None


# 7. A company with losses: the estimates are negative, not hidden
def test_loss_making_company():
    years = sample_years()
    years[1].net_margin_pct = Decimal("-4")

    result = estimate_service.calculate_estimates(years, 100)

    assert result.scenarios[0].net_income == Decimal("-42")
    assert result.scenarios[0].eps == Decimal("-0.42")


# 8. A year that ends on 29 February
def test_leap_day():
    assert estimate_service.one_year_later(date(2024, 2, 29)) == date(2025, 2, 28)