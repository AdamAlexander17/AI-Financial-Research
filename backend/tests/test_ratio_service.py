# Tests for the ratio calculations. Sample numbers only, no database, no network.
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services import ratio_service

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)


# A small stand-in for a FinancialRecord row
@dataclass
class SampleRecord:
    item: str
    period_end: date
    value: Decimal


def make_records() -> list[SampleRecord]:
    return [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("ebit", FY26, Decimal("150")),
        SampleRecord("depreciation", FY26, Decimal("50")),
        SampleRecord("net_income", FY26, Decimal("100")),
        SampleRecord("total_equity", FY26, Decimal("500")),
        SampleRecord("total_debt", FY26, Decimal("250")),
        SampleRecord("operating_cash_flow", FY26, Decimal("180")),
        SampleRecord("capital_expenditure", FY26, Decimal("-80")),
        SampleRecord("eps_basic", FY26, Decimal("5")),
        SampleRecord("revenue", FY25, Decimal("800")),
    ]


def test_ratios_of_the_latest_year():
    latest = ratio_service.calculate_year_ratios(make_records())[0]

    assert latest.period_end == FY26
    assert latest.ebitda == Decimal("200")
    assert latest.free_cash_flow == Decimal("100")
    assert latest.revenue_growth_pct == Decimal("25.00")
    assert latest.ebitda_margin_pct == Decimal("20.00")
    assert latest.net_margin_pct == Decimal("10.00")
    assert latest.roe_pct == Decimal("20.00")
    assert latest.debt_to_equity == Decimal("0.50")


def test_missing_numbers_give_none_not_zero():
    oldest = ratio_service.calculate_year_ratios(make_records())[1]

    assert oldest.period_end == FY25
    assert oldest.revenue == Decimal("800")
    assert oldest.ebitda is None
    assert oldest.net_margin_pct is None
    assert oldest.revenue_growth_pct is None


def test_zero_revenue_gives_none():
    records = [
        SampleRecord("revenue", FY26, Decimal("0")),
        SampleRecord("net_income", FY26, Decimal("10")),
    ]
    latest = ratio_service.calculate_year_ratios(records)[0]

    assert latest.net_margin_pct is None

# Sample numbers for the working capital ratios and ROCE
def make_working_capital_records() -> list[SampleRecord]:
    return [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("receivables", FY26, Decimal("100")),
        SampleRecord("inventory", FY26, Decimal("120")),
        SampleRecord("cost_of_goods_sold", FY26, Decimal("600")),
        SampleRecord("pretax_income", FY26, Decimal("130")),
        SampleRecord("interest_expense", FY26, Decimal("20")),
        SampleRecord("total_equity", FY26, Decimal("500")),
        SampleRecord("total_debt", FY26, Decimal("250")),
        SampleRecord("total_equity", FY25, Decimal("400")),
        SampleRecord("total_debt", FY25, Decimal("100")),
    ]


def test_working_capital_days_and_roce():
    latest = ratio_service.calculate_year_ratios(make_working_capital_records())[0]

    # 100 / 1000 * 365
    assert latest.debtor_days == Decimal("36.50")
    # 120 / 600 * 365
    assert latest.inventory_days == Decimal("73.00")
    # profit before interest 130 + 20 = 150
    # capital this year 750, last year 500, average 625, and 150 / 625 = 24%
    assert latest.roce_pct == Decimal("24.00")


def test_roce_needs_the_year_before():
    oldest = ratio_service.calculate_year_ratios(make_working_capital_records())[1]

    # no year before the oldest one, so there is no average capital
    assert oldest.roce_pct is None
    assert oldest.debtor_days is None


def test_inventory_days_need_the_cost_of_goods_sold():
    # make_records() has no cost of goods sold, receivables or pretax income
    latest = ratio_service.calculate_year_ratios(make_records())[0]

    assert latest.inventory_days is None
    assert latest.debtor_days is None
    assert latest.roce_pct is None


def test_valuation():
    valuation = ratio_service.calculate_valuation(Decimal("50"), 20, make_records())

    assert valuation.market_cap == Decimal("1000.00")
    assert valuation.eps == Decimal("5")
    assert valuation.eps_period_end == FY26
    assert valuation.pe == Decimal("10.00")


def test_no_pe_when_the_company_made_a_loss():
    records = [SampleRecord("eps_basic", FY26, Decimal("-2"))]
    valuation = ratio_service.calculate_valuation(Decimal("50"), 20, records)

    assert valuation.pe is None


def test_no_records_gives_empty_results():
    assert ratio_service.calculate_year_ratios([]) == []

    valuation = ratio_service.calculate_valuation(None, None, [])
    assert valuation.market_cap is None
    assert valuation.pe is None

# The ratios without meaning for a bank are taken out; the others stay
def test_hide_ratios_not_for_lenders():
    years = ratio_service.calculate_year_ratios(make_working_capital_records() + make_records())
    assert years[0].roce_pct is not None
    assert years[0].debt_to_equity is not None

    ratio_service.hide_ratios_not_for_lenders(years)

    latest = years[0]
    assert latest.ebitda is None
    assert latest.ebitda_margin_pct is None
    assert latest.free_cash_flow is None
    assert latest.debt_to_equity is None
    assert latest.debtor_days is None
    assert latest.inventory_days is None
    assert latest.roce_pct is None
    # growth, net margin and ROE are still meaningful for a bank
    assert latest.revenue_growth_pct == Decimal("25.00")
    assert latest.net_margin_pct == Decimal("10.00")
    assert latest.roe_pct == Decimal("20.00")


# Return on assets: net profit / average total assets
def test_return_on_assets():
    records = [
        SampleRecord("net_income", FY26, Decimal("100")),
        SampleRecord("total_assets", FY26, Decimal("9000")),
        SampleRecord("total_assets", FY25, Decimal("7000")),
    ]

    latest, oldest = ratio_service.calculate_year_ratios(records)

    # 100 / average of 9000 and 7000 = 100 / 8000
    assert latest.roa_pct == Decimal("1.25")
    # no year before the oldest one
    assert oldest.roa_pct is None


# Days payable and the cash conversion cycle
def test_days_payable_and_cash_conversion_cycle():
    records = make_working_capital_records()
    records.append(SampleRecord("payables", FY26, Decimal("60")))
    latest = ratio_service.calculate_year_ratios(records)[0]

    # 60 / 600 * 365
    assert latest.days_payable == Decimal("36.50")
    # debtor days 36.50 + inventory days 73.00 - days payable 36.50
    assert latest.cash_conversion_cycle == Decimal("73.00")


# Without the payables there is no cycle: a missing number is never counted as zero
def test_cash_conversion_cycle_needs_all_three_numbers():
    latest = ratio_service.calculate_year_ratios(make_working_capital_records())[0]

    assert latest.days_payable is None
    assert latest.cash_conversion_cycle is None


# A bank has no suppliers of goods: both numbers are hidden for a lender
def test_days_payable_is_hidden_for_lenders():
    records = make_working_capital_records()
    records.append(SampleRecord("payables", FY26, Decimal("60")))
    years = ratio_service.calculate_year_ratios(records)

    ratio_service.hide_ratios_not_for_lenders(years)

    assert years[0].days_payable is None
    assert years[0].cash_conversion_cycle is None


# Trailing P/E: the price against the profit of the last four quarters
def make_quarters(profits: list[str]) -> list[SampleRecord]:
    ends = [date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31), date(2025, 12, 31)]
    return [
        SampleRecord("quarterly_net_income", end, Decimal(profit))
        for end, profit in zip(ends, profits)
    ]


def test_trailing_pe_from_four_quarters():
    # 30 + 20 + 40 + 30 = 120 profit, 20 shares -> trailing EPS 6, price 60 -> P/E 10
    quarters = make_quarters(["30", "20", "40", "30"])
    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records(), quarters)

    assert valuation.trailing_eps == Decimal("6.00")
    assert valuation.trailing_period_end == date(2026, 9, 30)
    assert valuation.trailing_pe == Decimal("10.00")
    # the yearly P/E is still there, unchanged
    assert valuation.eps == Decimal("5")


# Three quarters are not a year: no trailing number at all, never a guessed one
def test_no_trailing_pe_with_fewer_than_four_quarters():
    quarters = make_quarters(["30", "20", "40"])
    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records(), quarters)

    assert valuation.trailing_eps is None
    assert valuation.trailing_period_end is None
    assert valuation.trailing_pe is None


# A quarter is missing in the middle: the four newest do not make one year
def test_no_trailing_pe_when_a_quarter_is_missing():
    quarters = make_quarters(["30", "20", "40"])
    quarters.append(SampleRecord("quarterly_net_income", date(2025, 9, 30), Decimal("30")))
    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records(), quarters)

    assert valuation.trailing_eps is None


# A loss over the four quarters: the EPS is shown, a P/E is not
def test_trailing_loss_has_no_pe():
    quarters = make_quarters(["-30", "-20", "10", "-20"])
    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records(), quarters)

    assert valuation.trailing_eps == Decimal("-3.00")
    assert valuation.trailing_pe is None


# No quarters (market data only): the trailing fields stay empty
def test_no_trailing_pe_without_quarters():
    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records())

    assert valuation.trailing_eps is None
    assert valuation.trailing_pe is None


# When every quarter has its own EPS (market data), those are added up. The profit and
# the share count are not used then: the quarterly EPS already knows the right shares.
def test_trailing_eps_prefers_the_quarterly_eps():
    quarters = make_quarters(["30", "20", "40", "30"])
    for record, eps in zip(make_quarters(["0", "0", "0", "0"]), ["1.6", "1.1", "2.2", "1.7"]):
        quarters.append(SampleRecord("quarterly_eps", record.period_end, Decimal(eps)))

    valuation = ratio_service.calculate_valuation(Decimal("66"), 20, make_records(), quarters)

    # 1.6 + 1.1 + 2.2 + 1.7 = 6.6 (profit / shares would give 6.0)
    assert valuation.trailing_eps == Decimal("6.60")
    assert valuation.trailing_pe == Decimal("10.00")


# One quarterly EPS is missing: fall back to profit / shares, never a sum of three
def test_trailing_eps_falls_back_when_a_quarterly_eps_is_missing():
    quarters = make_quarters(["30", "20", "40", "30"])
    for record in make_quarters(["0", "0", "0"]):
        quarters.append(SampleRecord("quarterly_eps", record.period_end, Decimal("2")))

    valuation = ratio_service.calculate_valuation(Decimal("60"), 20, make_records(), quarters)

    assert valuation.trailing_eps == Decimal("6.00")
