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