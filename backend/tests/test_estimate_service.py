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


# 3. Bear, base and bull use the 25th percentile, the median and the 75th percentile.
#    Growth, whole history, sorted: 5, 10, 20        -> quartiles 7.5, 10, 15
#    Margin, newest 3 years only, sorted: 8, 10, 12  -> quartiles 9, 10, 11
#    (the oldest margin, 9, is not used)
def test_three_scenarios():
    result = estimate_service.calculate_estimates(sample_years(), 100)

    assert result.method == "own history: revenue growth of all years, net margin of the newest years"
    assert result.period_end == date(2027, 3, 31)
    assert result.based_on_period_end == date(2026, 3, 31)
    assert [scenario.name for scenario in result.scenarios] == ["bear", "base", "bull"]

    bear, base, bull = result.scenarios
    # bear: growth 7.5%, margin 9% -> revenue 1075, profit 96.75, EPS 0.97
    assert bear.revenue_growth_pct == Decimal("7.5")
    assert bear.net_margin_pct == Decimal("9")
    assert bear.revenue == Decimal("1075")
    assert bear.net_income == Decimal("96.75")
    assert bear.eps == Decimal("0.97")
    assert bear.basis == (
        "25th percentile of growth in the history and of margin in the last 3 years"
    )
    # base: growth 10%, margin 10% -> revenue 1100, profit 110
    assert base.revenue_growth_pct == Decimal("10")
    assert base.net_margin_pct == Decimal("10")
    assert base.net_income == Decimal("110")
    # bull: growth 15%, margin 11% -> revenue 1150, profit 126.5
    assert bull.revenue == Decimal("1150")
    assert bull.net_income == Decimal("126.5")
    assert bull.basis == (
        "75th percentile of growth in the history and of margin in the last 3 years"
    )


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

    assert result.scenarios[1].net_income == Decimal("110")
    assert result.scenarios[1].eps is None


# 7. A company with losses: the estimates are negative, not hidden
def test_loss_making_company():
    years = sample_years()
    for year, margin in zip(years, ["-4", "-6", "-2", "-8"]):
        year.net_margin_pct = Decimal(margin)

    result = estimate_service.calculate_estimates(years, 100)

    # newest 3 margins sorted: -6, -4, -2 -> 25th percentile -5
    # bear: revenue 1075 x -5% = -53.75
    assert result.scenarios[0].net_margin_pct == Decimal("-5")
    assert result.scenarios[0].net_income == Decimal("-53.75")
    assert result.scenarios[0].eps == Decimal("-0.54")


# 8. A year that ends on 29 February
def test_leap_day():
    assert estimate_service.one_year_later(date(2024, 2, 29)) == date(2025, 2, 28)


# 9. One crash year and one recovery year do not decide the bear and the bull case
def test_one_extreme_year_does_not_stretch_the_range():
    # nine growth numbers like a real cyclical company: one crash (-47), one recovery (+59)
    growth = ["15", "-6", "4", "35", "59", "-4", "-47", "23", "34"]
    years = []
    for position, value in enumerate(growth):
        years.append(
            SampleYear(date(2026 - position, 3, 31), Decimal("1000"), Decimal(value), Decimal("8"))
        )

    bear, base, bull = estimate_service.calculate_estimates(years, 100).scenarios

    # sorted: -47, -6, -4, 4, 15, 23, 34, 35, 59 -> the 3rd, the 5th and the 7th value
    assert bear.revenue_growth_pct == Decimal("-4")
    assert base.revenue_growth_pct == Decimal("15")
    assert bull.revenue_growth_pct == Decimal("34")


# 10. With only two numbers the quartiles lie between them, never outside
def test_quartiles_of_two_values():
    low, middle, high = estimate_service.quartiles([Decimal("10"), Decimal("20")])

    assert (low, middle, high) == (Decimal("12.5"), Decimal("15"), Decimal("17.5"))


# 11. Old margins are not used: a company that had weak years long ago (a bank after a
#     bad-loan cycle) is estimated from the margins it has now.
def test_margin_comes_from_the_newest_years_only():
    # newest first: three years near 10%, then four old years near 1%
    margins = ["10", "11", "9", "1", "2", "1", "1"]
    years = []
    for position, value in enumerate(margins):
        years.append(
            SampleYear(date(2026 - position, 3, 31), Decimal("1000"), Decimal("5"), Decimal(value))
        )

    bear, base, bull = estimate_service.calculate_estimates(years, 100).scenarios

    # newest 3 sorted: 9, 10, 11 -> quartiles 9.5, 10, 10.5; the old 1% years change nothing
    assert bear.net_margin_pct == Decimal("9.5")
    assert base.net_margin_pct == Decimal("10")
    assert bull.net_margin_pct == Decimal("10.5")


# 12. With only two margins in the history, the text says two years, not three
def test_basis_names_the_real_number_of_margin_years():
    years = sample_years()[:3]
    years[2].net_margin_pct = None

    base = estimate_service.calculate_estimates(years, 100).scenarios[1]

    assert base.basis == "median of growth in the history and of margin in the last 2 years"


# 13. The second set: growth from the peers' pooled list, margin from the company itself
def test_peer_estimates_use_the_pooled_growth():
    # eight growth figures of three peers, sorted: 2, 4, 6, 8, 10, 12, 14, 16
    pooled = [Decimal(value) for value in ["10", "2", "14", "6", "16", "4", "12", "8"]]

    result = estimate_service.calculate_peer_estimates(sample_years(), 100, pooled, 3)

    assert result.method == (
        "peer growth: 8 yearly revenue growth figures of 3 peers, "
        "net margin of the company's own newest years"
    )
    assert result.period_end == date(2027, 3, 31)
    bear, base, bull = result.scenarios
    # quartiles of the pooled list: 5.5, 9, 12.5
    assert bear.revenue_growth_pct == Decimal("5.5")
    assert base.revenue_growth_pct == Decimal("9")
    assert bull.revenue_growth_pct == Decimal("12.5")
    # the margin is the company's own, exactly as in the first set: 9, 10, 11
    assert base.net_margin_pct == Decimal("10")
    # base: revenue 1000 x 1.09 = 1090, profit 109, EPS 1.09
    assert base.net_income == Decimal("109")
    assert base.eps == Decimal("1.09")
    assert base.basis == "median of peer growth and of own margin in the last 3 years"


# 14. Too few peer figures: no second set, never a guessed one
def test_peer_estimates_need_enough_figures():
    pooled = [Decimal("10")] * 5

    result = estimate_service.calculate_peer_estimates(sample_years(), 100, pooled, 2)

    assert result.method == "not enough peer history"
    assert result.scenarios == []
