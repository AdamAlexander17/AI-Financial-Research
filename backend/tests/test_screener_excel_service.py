# Tests for reading a Screener Excel export.
# Every test builds its own small Excel file in memory (test data): no real file, no network.
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.services import ratio_service, screener_excel_service
from app.services.screener_excel_service import ScreenerExcelError

FY25 = datetime(2025, 3, 31)
FY26 = datetime(2026, 3, 31)


# 1. The rows of a small sample file, in the same layout as a real export.
#    Money is in Rs. crore, the share count is a plain number. An empty list is an empty row.
def sample_rows() -> list[list]:
    return [
        ["COMPANY NAME", "SAMPLE COMPANY LTD (test data)"],
        ["CURRENT VERSION", 2.1],
        ["PROFIT & LOSS"],
        ["Report Date", FY25, FY26],
        ["Sales", 800, 1000],
        ["Raw Material Cost", 500, 620],
        ["Change in Inventory", 10, 20],
        ["Other Income", 5, 10],
        ["Depreciation", 30, 40],
        ["Interest", 15, 20],
        ["Profit before tax", 100, 130],
        ["Tax", 25, 30],
        ["Net profit", 75, 100],
        ["Dividend Amount", None, 20],
        [],
        ["Quarters"],
        ["Report Date", datetime(2025, 6, 30), datetime(2025, 9, 30), datetime(2025, 12, 31), FY26],
        ["Sales", 230, 250, 240, 280],
        ["Net profit", 20, 25, 15, 40],
        [],
        ["BALANCE SHEET"],
        ["Report Date", FY25, FY26],
        ["Equity Share Capital", 10, 10],
        ["Reserves", 390, 490],
        ["Borrowings", 100, 250],
        ["Other Liabilities", 100, 150],
        ["Total", 600, 900],
        ["Net Block", 300, 500],
        ["Other Assets", 300, 400],
        ["Total", 600, 900],
        ["Receivables", 80, 100],
        ["Inventory", 90, 120],
        ["Cash & Bank", 20, 30],
        ["No. of Equity Shares", 20000000, 100000000],
        [],
        ["CASH FLOW:"],
        ["Report Date", FY25, FY26],
        ["Cash from Operating Activity", 90, 150],
        [],
        ["DERIVED:"],
        ["Adjusted Equity Shares in Cr", 10, 10],
    ]


# 2. Turn rows into the bytes of an Excel file
def make_excel(rows: list[list], sheet_name: str = "Data Sheet") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# 3. Helper: the saved value of one item in one year (None when it was not saved)
def value_of(values, item: str, period_end: datetime) -> Decimal | None:
    for value in values:
        if value.item == item and value.period_end == period_end.date():
            return value.value
    return None


# 4. The company name and the four sections are read
def test_reads_the_name_and_the_four_sections():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    assert data.company_name == "SAMPLE COMPANY LTD (test data)"
    assert [period.period_end for period in data.profit_loss] == [date(2025, 3, 31), date(2026, 3, 31)]
    assert data.profit_loss[1].values["Sales"] == Decimal("1000")
    assert data.quarters[0].period_end == date(2025, 6, 30)
    assert data.balance_sheet[1].values["Borrowings"] == Decimal("250")
    assert data.cash_flow[0].values["Cash from Operating Activity"] == Decimal("90")


# 5. The second "Total" row is kept under its own name
def test_second_total_row_gets_its_own_name():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))
    latest = data.balance_sheet[1].values

    assert latest["Total"] == Decimal("900")
    assert latest["Total 2"] == Decimal("900")


# 6. An empty cell stays None: "not available" is not the same as zero
def test_empty_cell_is_none_not_zero():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    assert data.profit_loss[0].values["Dividend Amount"] is None
    assert data.profit_loss[1].values["Dividend Amount"] == Decimal("20")


# 7. The adjusted share count from the bottom row is added to the balance sheet years
def test_adjusted_shares_are_read():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    assert data.balance_sheet[0].values["Adjusted Equity Shares in Cr"] == Decimal("10")
    assert data.balance_sheet[1].values["Adjusted Equity Shares in Cr"] == Decimal("10")


# 8. A file that is not Excel is refused
def test_file_that_is_not_excel_is_refused():
    with pytest.raises(ScreenerExcelError, match="not a readable Excel file"):
        screener_excel_service.read_screener_excel(b"this is not an Excel file")


# 9. An Excel file without the data sheet is refused
def test_file_without_the_data_sheet_is_refused():
    file_bytes = make_excel(sample_rows(), sheet_name="Something else")

    with pytest.raises(ScreenerExcelError, match="no sheet called Data Sheet"):
        screener_excel_service.read_screener_excel(file_bytes)


# 10. A missing section is an error: we never return half of the data
def test_missing_section_is_refused():
    rows = [row for row in sample_rows() if row != ["CASH FLOW:"]]

    with pytest.raises(ScreenerExcelError, match="cash_flow is missing"):
        screener_excel_service.read_screener_excel(make_excel(rows))


# 11. Text where a number should be is an error, not a silent guess
def test_text_in_a_number_cell_is_refused():
    rows = sample_rows()
    rows[4] = ["Sales", 800, "about 1000"]

    with pytest.raises(ScreenerExcelError, match="Sales has a cell that is not a number"):
        screener_excel_service.read_screener_excel(make_excel(rows))


# 12. A file without the company name is refused
def test_missing_company_name_is_refused():
    rows = sample_rows()
    rows[0] = ["SOMETHING ELSE", "x"]

    with pytest.raises(ScreenerExcelError, match="company name is missing"):
        screener_excel_service.read_screener_excel(make_excel(rows))


# 13. Money is saved in rupees, and the numbers we calculate are right
def test_records_are_in_rupees():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))
    values = screener_excel_service.to_financial_values(data)

    crore = Decimal("10000000")
    assert value_of(values, "revenue", FY26) == 1000 * crore
    assert value_of(values, "net_income", FY26) == 100 * crore
    assert value_of(values, "total_debt", FY26) == 250 * crore
    assert value_of(values, "operating_cash_flow", FY26) == 150 * crore
    # EBIT = profit before tax 130 + interest 20 - other income 10
    assert value_of(values, "ebit", FY26) == 140 * crore
    # cost of goods sold = raw material 620 - change in inventory 20
    assert value_of(values, "cost_of_goods_sold", FY26) == 600 * crore
    # equity = share capital 10 + reserves 490
    assert value_of(values, "total_equity", FY26) == 500 * crore
    # liabilities = total assets 900 - equity 500
    assert value_of(values, "total_liabilities", FY26) == 400 * crore
    # the share count is not money: it is saved as it is
    assert value_of(values, "shares", FY26) == Decimal("100000000")


# 14. EPS uses the adjusted share count, so a share split does not break old years
def test_eps_uses_the_adjusted_shares():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))
    values = screener_excel_service.to_financial_values(data)

    # FY26: net profit 100 crore / 10 crore shares
    assert value_of(values, "eps_basic", FY26) == Decimal("10.00")
    # FY25: 75 crore / 10 crore adjusted shares, not / 2 crore shares before the split
    assert value_of(values, "eps_basic", FY25) == Decimal("7.50")


# 15. Without the adjusted row, EPS falls back to the share count of the year end
def test_eps_without_the_adjusted_row():
    rows = [row for row in sample_rows() if row[:1] != ["Adjusted Equity Shares in Cr"]]
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    # FY25: 75 crore / 2 crore shares
    assert value_of(values, "eps_basic", FY25) == Decimal("37.50")


# 16. A missing number is not saved at all, and a dividend is saved as money going out
def test_missing_number_is_skipped_and_dividend_is_negative():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "dividends_paid", FY25) is None
    assert value_of(values, "dividends_paid", FY26) == Decimal("-200000000")
    # the file has no capital expenditure row, so nothing is saved for it
    assert value_of(values, "capital_expenditure", FY26) is None


# 17. The records work with the ratio code that the Yahoo numbers already use
def test_records_work_with_the_ratio_service():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))
    values = screener_excel_service.to_financial_values(data)

    latest = ratio_service.calculate_year_ratios(values)[0]

    assert latest.period_end == date(2026, 3, 31)
    assert latest.revenue_growth_pct == Decimal("25.00")
    # EBITDA = EBIT 140 + depreciation 40 = 180, and 180 / 1000
    assert latest.ebitda_margin_pct == Decimal("18.00")
    assert latest.net_margin_pct == Decimal("10.00")
    assert latest.debt_to_equity == Decimal("0.50")
    # 100 / 1000 * 365
    assert latest.debtor_days == Decimal("36.50")
    # 120 / 600 * 365
    assert latest.inventory_days == Decimal("73.00")
    # (130 + 20) / average of capital 750 and 500
    assert latest.roce_pct == Decimal("24.00")
    # no capital expenditure in the file, so no free cash flow
    assert latest.free_cash_flow is None


# 18. A small file that unzips to something huge is refused before it is opened
def test_file_that_unzips_too_large_is_refused(monkeypatch):
    # a small limit for this test, so we do not have to build a huge file
    monkeypatch.setattr(screener_excel_service, "MAX_UNZIPPED_BYTES", 1000)

    with pytest.raises(ScreenerExcelError, match="too large"):
        screener_excel_service.read_screener_excel(make_excel(sample_rows()))


# 19. Rows after the limit are never read
def test_rows_after_the_limit_are_not_read(monkeypatch):
    monkeypatch.setattr(screener_excel_service, "MAX_ROWS", 5)

    rows = screener_excel_service.read_rows(make_excel(sample_rows()))

    assert len(rows) == 5


# 20. Columns after the limit are never read
def test_columns_after_the_limit_are_not_read(monkeypatch):
    monkeypatch.setattr(screener_excel_service, "MAX_COLUMNS", 2)

    rows = screener_excel_service.read_rows(make_excel(sample_rows()))

    assert max(len(row) for row in rows) == 2


# 21. A SIMULATED file where some rows are not there at all. (A real bank export keeps
#     these rows and leaves them empty; see test 24.) The point of the test:
#     missing rows give "not available", never a crash and never a zero.
def test_file_without_inventory_rows_still_reads():
    missing = {"Raw Material Cost", "Change in Inventory", "Inventory", "Receivables"}
    rows = [row for row in sample_rows() if not row or row[0] not in missing]

    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)
    latest = ratio_service.calculate_year_ratios(values)[0]

    assert value_of(values, "cost_of_goods_sold", FY26) is None
    assert value_of(values, "inventory", FY26) is None
    assert latest.inventory_days is None
    assert latest.debtor_days is None
    # the ratios that do not need those rows still work
    assert latest.net_margin_pct == Decimal("10.00")
    assert latest.roce_pct == Decimal("24.00")


# 22. A file in the tested layout has nothing to warn about, and its version is read
def test_tested_layout_has_no_warnings():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    assert data.version == "2.1"
    assert screener_excel_service.layout_warnings(data) == []


# 23. Another template version, or no version at all: the user is told
def test_untested_version_gives_a_warning():
    rows = sample_rows()
    rows[1] = ["CURRENT VERSION", 3.5]
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    warnings = screener_excel_service.layout_warnings(data)
    assert len(warnings) == 1
    assert "template version 3.5" in warnings[0]
    assert "Tested versions: 2.1" in warnings[0]

    rows[1] = []
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    assert "template version not stated" in screener_excel_service.layout_warnings(data)[0]


# 24. A row that is in the file but empty is normal (a real bank export has an empty
#     Inventory row): no warning
def test_empty_row_is_not_a_missing_row():
    rows = sample_rows()
    for row in rows:
        if row and row[0] in ("Inventory", "Raw Material Cost"):
            row[1:] = [None, None]

    data = screener_excel_service.read_screener_excel(make_excel(rows))

    assert screener_excel_service.layout_warnings(data) == []


# 25. Rows that are not in the file at all are listed by name, section by section
def test_missing_rows_are_listed():
    gone = {"Borrowings", "Tax", "Adjusted Equity Shares in Cr"}
    rows = [row for row in sample_rows() if not row or row[0] not in gone]
    # the second Total row (total assets) is taken out as well
    totals = [number for number, row in enumerate(rows) if row and row[0] == "Total"]
    del rows[totals[1]]

    data = screener_excel_service.read_screener_excel(make_excel(rows))
    warnings = screener_excel_service.layout_warnings(data)

    assert len(warnings) == 2
    assert warnings[0].startswith("Rows not found in the profit and loss section: Tax.")
    assert "balance sheet section: Total (assets), Borrowings, Adjusted Equity Shares in Cr" in warnings[1]


# 26. The quarters become their own records, in rupees, apart from the yearly numbers
def test_quarters_are_separate_records():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    quarterly = screener_excel_service.to_quarterly_values(data)
    yearly = screener_excel_service.to_financial_values(data)

    assert {record.statement for record in quarterly} == {"quarter"}
    # four quarters, sales and net profit each
    assert len(quarterly) == 8
    # 40 crore = 400,000,000 rupees
    assert value_of(quarterly, "quarterly_net_income", FY26) == Decimal("400000000")
    # no quarter slips into the yearly numbers: still two years, not five
    assert "quarter" not in {record.statement for record in yearly}
    assert len(ratio_service.calculate_year_ratios(yearly)) == 2
