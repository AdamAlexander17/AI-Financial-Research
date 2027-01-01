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


# 27. Helper: the sample file with other numbers in some rows.
#     changes: {row name: [FY25 value, FY26 value]}. Only the first row of that name is
#     changed, so "Total" means the first Total row (the liabilities side).
def rows_with(changes: dict) -> list[list]:
    rows = sample_rows()
    done = set()
    for row in rows:
        if row and row[0] in changes and row[0] not in done:
            row[1:] = changes[row[0]]
            done.add(row[0])
    return rows


#     The sample balance sheet without debt: equity 10 + reserves 390 (490) + other
#     liabilities 200 (400) = total 600 (900), so nothing is left for borrowings.
def rows_without_debt() -> list[list]:
    return rows_with({"Borrowings": [None, None], "Other Liabilities": [200, 400]})


#     Helper: the rows of one year that the proof reads, as the reader returns them
def proof_rows(**changes) -> dict:
    values = {
        "Equity Share Capital": Decimal("10"),
        "Reserves": Decimal("390"),
        "Borrowings": None,
        "Other Liabilities": Decimal("200"),
        "Total": Decimal("600"),
    }
    values.update(changes)
    return values


# 28. An empty Borrowings cell is saved as zero debt when the other rows add up to the total
def test_empty_borrowings_are_zero_when_the_rows_add_up():
    rows = rows_with({"Borrowings": [None, 250], "Other Liabilities": [200, 150]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    # FY25: 600 - 10 - 390 - 200 = 0, so the debt is zero (saved, not missing)
    saved = value_of(values, "total_debt", FY25)
    assert saved is not None
    assert saved == Decimal("0")
    # FY26 has a number in the cell: it is saved as it is
    assert value_of(values, "total_debt", FY26) == Decimal("2500000000")


# 29. An empty cell where something is left over proves nothing: the debt stays missing
def test_empty_borrowings_stay_missing_when_something_is_left_over():
    # FY25: 600 - 10 - 390 - 100 = 100 crore that no row explains
    rows = rows_with({"Borrowings": [None, 250]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "total_debt", FY25) is None
    assert value_of(values, "total_debt", FY26) == Decimal("2500000000")


# 30. A number in the cell is never replaced, and the debt of a year is saved only once,
#     also when the other rows alone already add up to the total
def test_filled_borrowings_are_never_replaced():
    rows = rows_with({"Borrowings": [100, 250], "Other Liabilities": [200, 400]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "total_debt", FY25) == Decimal("1000000000")
    debt_records = [value for value in values if value.item == "total_debt"]
    assert len(debt_records) == 2


# 31. A file without the Borrowings row at all has a layout we have not seen:
#     nothing is assumed, even when the other rows add up
def test_missing_borrowings_row_is_never_zero():
    rows = [row for row in rows_without_debt() if row[:1] != ["Borrowings"]]
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "total_debt", FY25) is None
    assert value_of(values, "total_debt", FY26) is None
    assert screener_excel_service.empty_cell_notes(data) == []


# 32. The proof itself: every row must be there, and a missing row is never counted as zero
def test_proof_needs_every_row():
    check = screener_excel_service.borrowings_are_zero

    assert check(proof_rows()) is True
    # the cell has a number (even zero): the rule is only for an empty cell
    assert check(proof_rows(Borrowings=Decimal("0"))) is False
    assert check(proof_rows(Borrowings=Decimal("5"))) is False
    # in each case the rows would add up if the missing one were counted as zero
    assert check(proof_rows(**{"Other Liabilities": None, "Total": Decimal("400")})) is False
    assert check(proof_rows(Reserves=None, Total=Decimal("210"))) is False
    assert check(proof_rows(**{"Equity Share Capital": None, "Total": Decimal("590")})) is False
    assert check(proof_rows(Total=None)) is False

    # the Borrowings row is not in the file at all
    without_row = proof_rows()
    del without_row["Borrowings"]
    assert check(without_row) is False


# 33. A balance sheet whose total is zero cannot prove anything
def test_proof_needs_a_total_above_zero():
    check = screener_excel_service.borrowings_are_zero
    zero = Decimal("0")

    empty_sheet = proof_rows(**{"Equity Share Capital": zero, "Reserves": zero, "Other Liabilities": zero, "Total": zero})
    assert check(empty_sheet) is False
    # reserves below zero (a company with losses) are fine: 10 - 50 + 640 = 600
    assert check(proof_rows(Reserves=Decimal("-50"), **{"Other Liabilities": Decimal("640")})) is True


# 34. Only the rounding of the printed numbers is allowed: 0.02 crore, on both sides
@pytest.mark.parametrize(
    "other_liabilities, expected",
    [
        ("200.00", True),
        # 0.02 crore is left over: still rounding
        ("199.98", True),
        ("200.02", True),
        # 0.03 crore is left over: that could be a small loan
        ("199.97", False),
        ("200.03", False),
        ("199", False),
        ("201", False),
    ],
)
def test_proof_allows_only_rounding(other_liabilities, expected):
    values = proof_rows(**{"Other Liabilities": Decimal(other_liabilities)})

    assert screener_excel_service.borrowings_are_zero(values) is expected


# 35. With the proven zero, a company without debt gets its debt to equity and its ROCE
def test_company_without_debt_gets_its_ratios():
    data = screener_excel_service.read_screener_excel(make_excel(rows_without_debt()))
    values = screener_excel_service.to_financial_values(data)

    latest, older = ratio_service.calculate_year_ratios(values)

    assert latest.debt_to_equity == Decimal("0.00")
    # capital = equity alone: (130 + 20) / average of 500 and 400
    assert latest.roce_pct == Decimal("33.33")
    assert older.debt_to_equity == Decimal("0.00")
    # the first year has no year before it, so no average capital
    assert older.roce_pct is None


# 36. Without the proof the gap stays a gap: no debt to equity and no ROCE
def test_unproven_empty_borrowings_give_no_ratios():
    data = screener_excel_service.read_screener_excel(make_excel(rows_with({"Borrowings": [None, None]})))
    values = screener_excel_service.to_financial_values(data)

    latest, older = ratio_service.calculate_year_ratios(values)

    assert latest.debt_to_equity is None
    assert latest.roce_pct is None
    assert older.debt_to_equity is None


# 37. A file where every Borrowings cell has a number has nothing to say
def test_no_borrowings_note_for_a_filled_row():
    data = screener_excel_service.read_screener_excel(make_excel(sample_rows()))

    assert screener_excel_service.empty_cell_notes(data) == []


# 38. The user is told in which years the debt was saved as zero
def test_borrowings_note_names_the_proven_years():
    one_year = rows_with({"Borrowings": [None, 250], "Other Liabilities": [200, 150]})
    data = screener_excel_service.read_screener_excel(make_excel(one_year))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 1
    assert "empty for the year ended 2025-03-31." in notes[0]
    assert "saved as zero" in notes[0]
    assert "2026-03-31" not in notes[0]

    data = screener_excel_service.read_screener_excel(make_excel(rows_without_debt()))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 1
    assert "empty for the years ended 2025-03-31, 2026-03-31." in notes[0]


# 39. And in which years the file gives no debt at all
def test_borrowings_note_names_the_unproven_years():
    # FY25 adds up (zero debt), FY26 does not (900 - 10 - 490 - 150 = 250 left over)
    rows = rows_with({"Borrowings": [None, None], "Other Liabilities": [200, 150]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 2
    assert "year ended 2025-03-31." in notes[0]
    assert "saved as zero" in notes[0]
    assert "year ended 2026-03-31." in notes[1]
    assert "the file gives no debt there" in notes[1]
    assert "saved as zero" not in notes[1]


# 40. A year without a balance sheet total has no balance sheet: no note about its debt
def test_no_borrowings_note_for_a_year_without_a_total():
    rows = rows_with({"Borrowings": [None, 250], "Total": [None, 900]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert screener_excel_service.empty_cell_notes(data) == []
    assert value_of(values, "total_debt", FY25) is None


# 41. Helper: a sample file whose profit and loss rows add up to the profit before tax
#     without any interest. The Interest cells are empty, and a new cost row makes up
#     the rest:  FY25: 800 + 10 + 5 - 500 - 185 - 30 = 100
#                FY26: 1000 + 20 + 10 - 620 - 240 - 40 = 130
#     borrowings: the Borrowings cells of the two years (see rows_with)
def rows_without_interest(borrowings: list, other_liabilities: list) -> list[list]:
    rows = rows_with(
        {"Borrowings": borrowings, "Other Liabilities": other_liabilities, "Interest": [None, None]}
    )
    position = rows.index(["Other Income", 5, 10])
    rows.insert(position, ["Other Expenses", 185, 240])
    return rows


#     The same, for a company without debt in both years
def rows_without_debt_and_interest() -> list[list]:
    return rows_without_interest([None, None], [200, 400])


#     Helper: the profit and loss rows of one year, as the reader returns them.
#     1000 + 20 + 10 - 620 - 240 - 40 = 130, and the Interest cell is empty.
def profit_rows(**changes) -> dict:
    values = {
        "Sales": Decimal("1000"),
        "Raw Material Cost": Decimal("620"),
        "Change in Inventory": Decimal("20"),
        "Power and Fuel": None,
        "Other Mfr. Exp": None,
        "Employee Cost": None,
        "Selling and admin": None,
        "Other Expenses": Decimal("240"),
        "Other Income": Decimal("10"),
        "Depreciation": Decimal("40"),
        "Interest": None,
        "Profit before tax": Decimal("130"),
    }
    values.update(changes)
    return values


# 42. No debt at the year end and rows that add up: the empty Interest cell is zero,
#     and the numbers that need the interest can be calculated
def test_empty_interest_is_zero_for_a_company_without_debt():
    data = screener_excel_service.read_screener_excel(make_excel(rows_without_debt_and_interest()))
    values = screener_excel_service.to_financial_values(data)

    saved = value_of(values, "interest_expense", FY26)
    assert saved is not None
    assert saved == Decimal("0")
    assert value_of(values, "interest_expense", FY25) == Decimal("0")
    # EBIT = profit before tax 130 + interest 0 - other income 10
    assert value_of(values, "ebit", FY26) == Decimal("1200000000")
    # the interest of a year is saved only once
    assert len([value for value in values if value.item == "interest_expense"]) == 2

    latest = ratio_service.calculate_year_ratios(values)[0]
    # EBITDA = EBIT 120 + depreciation 40 = 160, and 160 / 1000
    assert latest.ebitda_margin_pct == Decimal("16.00")
    # (130 + 0) / average of capital 500 and 400
    assert latest.roce_pct == Decimal("28.89")


# 43. The rows add up, but the year ends with debt: the interest may sit inside another
#     cost row (seen in the real file of a life insurer), so it stays missing
def test_empty_interest_stays_missing_when_there_is_debt():
    rows = rows_without_interest([100, 250], [100, 150])
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "interest_expense", FY25) is None
    assert value_of(values, "interest_expense", FY26) is None
    assert value_of(values, "ebit", FY26) is None
    assert ratio_service.calculate_year_ratios(values)[0].roce_pct is None


# 44. The interest is judged year by year: zero in the year without debt only
def test_empty_interest_is_judged_year_by_year():
    # FY25 ends without debt (600 - 10 - 390 - 200 = 0), FY26 has borrowings of 250
    rows = rows_without_interest([None, 250], [200, 150])
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "interest_expense", FY25) == Decimal("0")
    assert value_of(values, "interest_expense", FY26) is None


# 45. No debt, but the rows leave something over: the interest stays missing
def test_empty_interest_stays_missing_when_something_is_left_over():
    # without the "Other Expenses" row: 1000 + 20 + 10 - 620 - 40 = 370, not 130
    rows = rows_with({"Borrowings": [None, None], "Other Liabilities": [200, 400], "Interest": [None, None]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "total_debt", FY26) == Decimal("0")
    assert value_of(values, "interest_expense", FY26) is None
    assert value_of(values, "ebit", FY26) is None


# 46. A number in the Interest cell is never replaced
def test_filled_interest_is_never_replaced():
    data = screener_excel_service.read_screener_excel(make_excel(rows_without_debt()))
    values = screener_excel_service.to_financial_values(data)

    assert value_of(values, "interest_expense", FY26) == Decimal("200000000")
    assert len([value for value in values if value.item == "interest_expense"]) == 2


# 47. The year ends without debt: a printed zero counts, a proven zero counts,
#     a number does not, and an empty cell without proof does not
def test_years_without_debt():
    def years(borrowings, other_liabilities):
        rows = rows_with({"Borrowings": borrowings, "Other Liabilities": other_liabilities})
        data = screener_excel_service.read_screener_excel(make_excel(rows))
        return screener_excel_service.years_without_debt(data)

    assert years([0, 250], [200, 150]) == {date(2025, 3, 31)}
    assert years([None, None], [200, 400]) == {date(2025, 3, 31), date(2026, 3, 31)}
    assert years([100, 250], [100, 150]) == set()
    assert years([None, None], [100, 150]) == set()


# 48. The proof for the interest: the cell must be empty, and sales and profit must be there
def test_interest_proof_needs_its_rows():
    check = screener_excel_service.interest_is_zero

    assert check(profit_rows()) is True
    # the cell has a number (even zero): the rule is only for an empty cell
    assert check(profit_rows(Interest=Decimal("0"))) is False
    assert check(profit_rows(Interest=Decimal("5"))) is False
    assert check(profit_rows(Sales=None)) is False
    assert check(profit_rows(**{"Profit before tax": None})) is False
    # a missing profit is never counted as zero: here the rows add up to exactly zero
    # (1000 + 20 + 10 - 620 - 370 - 40), and that still proves nothing
    no_profit = profit_rows(**{"Other Expenses": Decimal("370"), "Profit before tax": None})
    assert check(no_profit) is False

    # the Interest row is not in the file at all
    without_row = profit_rows()
    del without_row["Interest"]
    assert check(without_row) is False

    # a year without sales cannot prove anything, even when every row is zero or empty
    nothing = {name: None for name in profit_rows()}
    nothing["Sales"] = Decimal("0")
    nothing["Profit before tax"] = Decimal("0")
    assert check(nothing) is False

    # a loss is fine: 1000 + 20 + 10 - 620 - 500 - 40 = -130
    loss = profit_rows(**{"Other Expenses": Decimal("500"), "Profit before tax": Decimal("-130")})
    assert check(loss) is True


# 49. Every cost row is taken off and both income rows are added. An empty row counts
#     as nothing. Each row is tried with 50 more: the sum no longer fits, and it fits
#     again when the profit moves by the same 50 in the right direction.
@pytest.mark.parametrize(
    "row, effect_on_profit",
    [
        ("Raw Material Cost", -50),
        ("Power and Fuel", -50),
        ("Other Mfr. Exp", -50),
        ("Employee Cost", -50),
        ("Selling and admin", -50),
        ("Other Expenses", -50),
        ("Depreciation", -50),
        ("Change in Inventory", 50),
        ("Other Income", 50),
    ],
)
def test_interest_proof_uses_every_row(row, effect_on_profit):
    check = screener_excel_service.interest_is_zero
    values = profit_rows()
    values[row] = (values[row] or Decimal("0")) + 50

    assert check(values) is False

    values["Profit before tax"] = values["Profit before tax"] + effect_on_profit
    assert check(values) is True


# 50. Only the rounding of the printed numbers is allowed here too: 0.02 crore
@pytest.mark.parametrize(
    "profit, expected",
    [
        ("130.00", True),
        ("130.02", True),
        ("129.98", True),
        ("130.03", False),
        ("129.97", False),
        ("131", False),
    ],
)
def test_interest_proof_allows_only_rounding(profit, expected):
    values = profit_rows(**{"Profit before tax": Decimal(profit)})

    assert screener_excel_service.interest_is_zero(values) is expected


# 51. The user is told in which years the interest was saved as zero
def test_interest_note_names_the_proven_years():
    data = screener_excel_service.read_screener_excel(make_excel(rows_without_debt_and_interest()))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 2
    assert "Borrowings cell is empty for the years ended 2025-03-31, 2026-03-31." in notes[0]
    assert "Interest cell is empty for the years ended 2025-03-31, 2026-03-31." in notes[1]
    assert "the interest is saved as zero" in notes[1]


# 52. And in which years the file gives no interest: here both years end with debt
def test_interest_note_names_the_unproven_years():
    rows = rows_without_interest([100, 250], [100, 150])
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 1
    assert "Interest cell is empty for the years ended 2025-03-31, 2026-03-31." in notes[0]
    assert "does not prove that the interest is zero" in notes[0]
    assert "saved as zero" not in notes[0]

    # one year of each kind: two notes, each with its own year
    rows = rows_without_interest([None, 250], [200, 150])
    data = screener_excel_service.read_screener_excel(make_excel(rows))
    notes = screener_excel_service.empty_cell_notes(data)

    assert len(notes) == 3
    assert "Borrowings cell is empty for the year ended 2025-03-31." in notes[0]
    assert "Interest cell is empty for the year ended 2025-03-31." in notes[1]
    assert "the interest is saved as zero" in notes[1]
    assert "Interest cell is empty for the year ended 2026-03-31." in notes[2]
    assert "does not prove" in notes[2]


# 53. A year without sales has no profit and loss account: no note about its interest
def test_no_interest_note_for_a_year_without_sales():
    rows = rows_with({"Sales": [None, 1000], "Interest": [None, 20]})
    data = screener_excel_service.read_screener_excel(make_excel(rows))

    assert screener_excel_service.empty_cell_notes(data) == []
