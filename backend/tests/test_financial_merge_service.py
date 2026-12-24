# Tests for merging uploaded numbers with market data. Sample numbers only: no database, no network.
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services import financial_merge_service, ratio_service

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)

FILE = "Screener Excel (uploaded)"
MARKET = "Test market data"


# 1. A small stand-in for a saved record (test data)
@dataclass
class SampleRecord:
    item: str
    period_end: date
    value: Decimal
    source: str = MARKET


# 2. Helper: one merged number, or None when it is not in the list
def find(merged, item: str, period_end: date):
    for value in merged:
        if value.item == item and value.period_end == period_end:
            return value
    return None


# 3. Rule 1: a number from the file wins, the market number is not used
def test_file_number_wins():
    uploaded = [SampleRecord("revenue", FY26, Decimal("1000"))]
    market = [SampleRecord("revenue", FY26, Decimal("1020"))]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    assert len(merged) == 1
    assert merged[0].value == Decimal("1000")
    assert merged[0].source == FILE


# 4. Rule 2: market data fills a gap when the sales of the year agree
def test_market_fills_a_gap_when_sales_agree():
    uploaded = [SampleRecord("revenue", FY26, Decimal("1000"))]
    market = [
        # 2% apart: inside the 5% limit
        SampleRecord("revenue", FY26, Decimal("1020")),
        SampleRecord("capital_expenditure", FY26, Decimal("-80")),
    ]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    filled = find(merged, "capital_expenditure", FY26)
    assert filled.value == Decimal("-80")
    # the source of every number is kept, so a report can name it
    assert filled.source == MARKET
    assert find(merged, "revenue", FY26).source == FILE


# 5. Rule 2: no filling when the sales are far apart (maybe another company)
def test_market_does_not_fill_when_sales_disagree():
    uploaded = [SampleRecord("revenue", FY26, Decimal("1000"))]
    market = [
        SampleRecord("revenue", FY26, Decimal("5000")),
        SampleRecord("capital_expenditure", FY26, Decimal("-80")),
    ]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    assert find(merged, "capital_expenditure", FY26) is None
    assert len(merged) == 1


# 6. Rule 2: no filling when the year cannot be checked at all
def test_market_does_not_fill_when_sales_cannot_be_checked():
    # the file has this year, but no sales number for it
    uploaded = [SampleRecord("net_income", FY26, Decimal("100"))]
    market = [SampleRecord("capital_expenditure", FY26, Decimal("-80"))]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    assert find(merged, "capital_expenditure", FY26) is None


# 7. Rule 3: a year that only the market data has is kept
def test_year_only_in_market_data_is_kept():
    uploaded = [SampleRecord("revenue", FY25, Decimal("800"))]
    market = [
        SampleRecord("revenue", FY25, Decimal("800")),
        SampleRecord("revenue", FY26, Decimal("1000")),
    ]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    assert find(merged, "revenue", FY26).source == MARKET
    assert find(merged, "revenue", FY25).source == FILE


# 8. No upload at all: the market data comes back unchanged
def test_without_an_upload_the_market_data_is_unchanged():
    market = [SampleRecord("revenue", FY26, Decimal("1000"))]

    merged = financial_merge_service.merge_records([], FILE, market)

    assert len(merged) == 1
    assert merged[0].source == MARKET


# 9. The limit itself: 5% apart still agrees, a little more does not
def test_sales_agree_limit():
    assert financial_merge_service.sales_agree(Decimal("1050"), Decimal("1000")) is True
    assert financial_merge_service.sales_agree(Decimal("1051"), Decimal("1000")) is False
    # a missing or zero number can never be called "agreeing"
    assert financial_merge_service.sales_agree(None, Decimal("1000")) is False
    assert financial_merge_service.sales_agree(Decimal("1000"), None) is False
    assert financial_merge_service.sales_agree(Decimal("1000"), Decimal("0")) is False


# 10. The merged list works with the ratio code: free cash flow from two sources
def test_merged_numbers_work_with_the_ratio_service():
    uploaded = [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("operating_cash_flow", FY26, Decimal("180")),
        SampleRecord("revenue", FY25, Decimal("800")),
        SampleRecord("operating_cash_flow", FY25, Decimal("150")),
        SampleRecord("revenue", FY24, Decimal("700")),
        SampleRecord("operating_cash_flow", FY24, Decimal("120")),
    ]
    market = [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("capital_expenditure", FY26, Decimal("-80")),
        SampleRecord("revenue", FY25, Decimal("800")),
        SampleRecord("capital_expenditure", FY25, Decimal("-60")),
    ]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)
    years = ratio_service.calculate_year_ratios(merged)

    # 180 - 80 and 150 - 60
    assert years[0].free_cash_flow == Decimal("100")
    assert years[1].free_cash_flow == Decimal("90")
    # the market data has no FY24, so there is no capital expenditure: not available
    assert years[2].free_cash_flow is None
    # growth still comes from the file's own sales: 800 -> 1000
    assert years[0].revenue_growth_pct == Decimal("25.00")


# 11. Debt far apart: one note with both numbers in crore, for the newest year
def test_debt_note_when_the_sources_disagree():
    crore = Decimal("10000000")
    uploaded = [
        SampleRecord("total_debt", FY26, Decimal("149.74") * crore),
        SampleRecord("total_debt", FY25, Decimal("357.96") * crore),
    ]
    market = [
        SampleRecord("total_debt", FY26, Decimal("11.91") * crore),
        SampleRecord("total_debt", FY25, Decimal("140.29") * crore),
    ]

    notes = financial_merge_service.debt_notes(uploaded, market)

    # only one note, for the newest year
    assert len(notes) == 1
    assert "year ended 2026-03-31" in notes[0]
    assert "the file says 149.74 crore, market data says 11.91 crore" in notes[0]
    assert "define debt differently" in notes[0]


# 12. Debt that agrees, or that only one source has: no note
def test_no_debt_note_when_the_sources_agree_or_cannot_be_compared():
    uploaded = [SampleRecord("total_debt", FY26, Decimal("1000"))]

    # 3% apart
    assert financial_merge_service.debt_notes(uploaded, [SampleRecord("total_debt", FY26, Decimal("1030"))]) == []
    # the market data has no debt for this year
    assert financial_merge_service.debt_notes(uploaded, [SampleRecord("total_debt", FY25, Decimal("5"))]) == []
    assert financial_merge_service.debt_notes(uploaded, []) == []
    # both are zero: nothing to say
    zero = [SampleRecord("total_debt", FY26, Decimal("0"))]
    assert financial_merge_service.debt_notes(zero, zero) == []


# 13. The file has debt and the market data says zero: this is a difference, not a crash
def test_debt_note_when_one_source_says_zero():
    uploaded = [SampleRecord("total_debt", FY26, Decimal("1000"))]
    market = [SampleRecord("total_debt", FY26, Decimal("0"))]

    assert len(financial_merge_service.debt_notes(uploaded, market)) == 1


# 14. Sales far apart: one note that counts the years; sales that agree: no note
def test_sales_note_counts_the_years_that_differ():
    uploaded = [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("revenue", FY25, Decimal("800")),
    ]
    market = [
        SampleRecord("revenue", FY26, Decimal("1000")),
        # FY25 is far apart
        SampleRecord("revenue", FY25, Decimal("80")),
    ]

    notes = financial_merge_service.sales_notes(uploaded, market)

    assert len(notes) == 1
    assert "in 1 of 2 years" in notes[0]
    assert "another company or use another unit" in notes[0]
    assert financial_merge_service.sales_notes(uploaded, uploaded) == []


# 15. No year in common: we say that the file could not be checked
def test_sales_note_when_nothing_can_be_compared():
    uploaded = [SampleRecord("revenue", FY26, Decimal("1000"))]

    notes = financial_merge_service.sales_notes(uploaded, [])

    assert notes == ["The uploaded file could not be checked against market data: no year in common."]


# 16. A bank: the market data has no sales number, so the check uses net profit.
#     When the net profit agrees, market data may fill a gap, and there is no note.
def test_check_falls_back_to_net_profit():
    uploaded = [
        SampleRecord("revenue", FY26, Decimal("5000")),
        SampleRecord("net_income", FY26, Decimal("800")),
    ]
    market = [
        SampleRecord("net_income", FY26, Decimal("810")),
        SampleRecord("total_assets", FY26, Decimal("90000")),
    ]

    label, file_values, market_values = financial_merge_service.pick_check(uploaded, market)
    merged = financial_merge_service.merge_records(uploaded, FILE, market)

    assert label == "Net profit"
    assert file_values == {FY26: Decimal("800")}
    assert find(merged, "total_assets", FY26).source == MARKET
    assert financial_merge_service.sales_notes(uploaded, market) == []


# 17. The same bank with a net profit that is far apart: no filling, and a note that says why
def test_net_profit_far_apart_is_reported():
    uploaded = [SampleRecord("net_income", FY26, Decimal("800"))]
    market = [
        SampleRecord("net_income", FY26, Decimal("80")),
        SampleRecord("total_assets", FY26, Decimal("90000")),
    ]

    merged = financial_merge_service.merge_records(uploaded, FILE, market)
    notes = financial_merge_service.sales_notes(uploaded, market)

    assert find(merged, "total_assets", FY26) is None
    assert "Net profit: the uploaded file differs from market data" in notes[0]


# 18. Sales are used whenever both sources have them, also when net profit is there too
def test_sales_come_before_net_profit():
    records = [
        SampleRecord("revenue", FY26, Decimal("1000")),
        SampleRecord("net_income", FY26, Decimal("100")),
    ]

    label, file_values, market_values = financial_merge_service.pick_check(records, records)

    assert label == "Sales"


# 19. Receivables far apart (real numbers of an IT company, Rs. crore): one note
def test_receivables_note_when_the_sources_disagree():
    crore = Decimal("10000000")
    uploaded = [SampleRecord("receivables", FY26, Decimal("67714") * crore)]
    market = [SampleRecord("receivables", FY26, Decimal("57630") * crore)]

    notes = financial_merge_service.receivables_notes(uploaded, market)

    assert len(notes) == 1
    assert "the file says 67714.00 crore, market data says 57630.00 crore" in notes[0]
    assert "debtor days here use the file's figure" in notes[0]
    # the same numbers on both sides: no note
    assert financial_merge_service.receivables_notes(uploaded, uploaded) == []
