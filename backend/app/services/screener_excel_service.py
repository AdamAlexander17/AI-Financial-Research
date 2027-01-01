# 1. Imports
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from app.integrations.market_data_client import QUARTER_STATEMENT, FinancialValue
from app.services.financial_math_service import round_two_places

# 2. Names we look for in the file
#    Screener keeps all raw numbers in one sheet called "Data Sheet".
SHEET_NAME = "Data Sheet"
DATE_ROW_LABEL = "Report Date"
COMPANY_NAME_LABEL = "COMPANY NAME"
ADJUSTED_SHARES_LABEL = "Adjusted Equity Shares in Cr"
VERSION_LABEL = "CURRENT VERSION"

#    The versions of the Screener template we have read real files of.
#    Another version may have other rows, so the user is told about it.
TESTED_VERSIONS = ["2.1"]

#    Safety limits. An Excel file is a zip file: a small upload can unzip to something huge
#    and keep the server busy for minutes. A real export unzips to about 140 KB and its
#    data sheet has about 90 rows and 11 columns, so these limits are far above real files.
MAX_UNZIPPED_BYTES = 5 * 1024 * 1024
MAX_ZIP_PARTS = 200
MAX_ROWS = 500
MAX_COLUMNS = 30

#    title in column A of the file -> the name we use in our code
SECTION_TITLES = {
    "PROFIT & LOSS": "profit_loss",
    "Quarters": "quarters",
    "BALANCE SHEET": "balance_sheet",
    "CASH FLOW:": "cash_flow",
}


# 3. Our own error: the file is not a Screener export we can read
class ScreenerExcelError(Exception):
    pass


# 4. The numbers of one year (or one quarter)
#    values: row name from the file -> number, for example "Sales" -> 2611.59
@dataclass
class ScreenerPeriod:
    period_end: date
    values: dict[str, Decimal | None]


# 5. Everything we read from one file
@dataclass
class ScreenerData:
    company_name: str
    profit_loss: list[ScreenerPeriod]
    quarters: list[ScreenerPeriod]
    balance_sheet: list[ScreenerPeriod]
    cash_flow: list[ScreenerPeriod]
    # the template version written in the file, None when the file does not say
    version: str | None = None


# 6. Open the file and return every row of the data sheet as a list
def read_rows(file_bytes: bytes) -> list[tuple]:
    # 6a. look at the zip directory first. This reads only the list of parts and their
    #     sizes, it does not unzip anything, so a hostile file is refused at once.
    try:
        with zipfile.ZipFile(BytesIO(file_bytes)) as archive:
            parts = archive.infolist()
    except zipfile.BadZipFile as error:
        raise ScreenerExcelError("The file is not a readable Excel file") from error
    unzipped_size = sum(part.file_size for part in parts)
    if len(parts) > MAX_ZIP_PARTS or unzipped_size > MAX_UNZIPPED_BYTES:
        raise ScreenerExcelError("The file is too large")

    # 6b. open the Excel file from memory; a broken file raises our own error
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True)
    except Exception as error:
        raise ScreenerExcelError("The file is not a readable Excel file") from error

    # 6c. the sheet must be there, otherwise this is not a Screener export
    if SHEET_NAME not in workbook.sheetnames:
        workbook.close()
        raise ScreenerExcelError(f"The file has no sheet called {SHEET_NAME}")

    # 6d. copy the rows out, then close the file. Reading stops at the limits,
    #     so a sheet with a million rows is never loaded into memory.
    rows = list(
        workbook[SHEET_NAME].iter_rows(max_row=MAX_ROWS, max_col=MAX_COLUMNS, values_only=True)
    )
    workbook.close()
    return rows


# 7. Turn one cell into a Decimal. An empty cell stays None (not available).
def to_decimal(value, label: str) -> Decimal | None:
    if value is None or value == "":
        return None
    # bool is also an int in Python, so we check it first
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ScreenerExcelError(f"The row {label} has a cell that is not a number")
    # str() first, so 2611.59 stays 2611.59 and does not become 2611.5900000001
    return Decimal(str(value))


# 8. Read one section. start is the row number of the section title.
def read_section(rows: list[tuple], start: int) -> list[ScreenerPeriod]:
    # 8a. the row after the title holds the dates
    date_row = rows[start + 1]
    if date_row[0] != DATE_ROW_LABEL:
        raise ScreenerExcelError(f"No {DATE_ROW_LABEL} row under {rows[start][0]}")

    # 8b. one period for every column that has a date
    periods = {}
    for column in range(1, len(date_row)):
        if isinstance(date_row[column], datetime):
            periods[column] = ScreenerPeriod(period_end=date_row[column].date(), values={})

    # 8c. every row below, until the first row with an empty name
    for row in rows[start + 2:]:
        label = row[0]
        if label is None:
            break
        label = str(label).strip()
        # the balance sheet has two rows called "Total": the second becomes "Total 2"
        if periods and label in next(iter(periods.values())).values:
            label = label + " 2"
        for column, period in periods.items():
            period.values[label] = to_decimal(row[column], label)

    return list(periods.values())


# 9. Read a Screener export. This is the one function other files call.
def read_screener_excel(file_bytes: bytes) -> ScreenerData:
    rows = read_rows(file_bytes)

    # 9a. the company name is in the first row
    if not rows or rows[0][0] != COMPANY_NAME_LABEL or not rows[0][1]:
        raise ScreenerExcelError("The company name is missing in the file")
    company_name = str(rows[0][1]).strip()

    # 9b. find every section by its title in column A
    sections = {}
    for number, row in enumerate(rows):
        if row and row[0] in SECTION_TITLES:
            sections[SECTION_TITLES[row[0]]] = read_section(rows, number)

    # 9c. all four sections must be there
    for name in SECTION_TITLES.values():
        if name not in sections:
            raise ScreenerExcelError(f"The section {name} is missing in the file")


    # 9d. the share count adjusted for splits and bonus issues has its own row near
    #     the bottom. Its columns are the same as the years of the balance sheet.
    for row in rows:
        if row and row[0] == ADJUSTED_SHARES_LABEL:
            for position, period in enumerate(sections["balance_sheet"]):
                if position + 1 < len(row):
                    period.values[ADJUSTED_SHARES_LABEL] = to_decimal(
                        row[position + 1], ADJUSTED_SHARES_LABEL
                    )

    # 9e. the template version is in one of the first rows
    version = None
    for row in rows:
        if row and row[0] == VERSION_LABEL and len(row) > 1 and row[1] is not None:
            version = str(row[1]).strip()

    return ScreenerData(company_name=company_name, version=version, **sections)



# 10. Units. Screener writes money in Rs. crore. We save rupees, like the Yahoo numbers.
#     1 crore = 10,000,000
CRORE = Decimal("10000000")

#     our name -> row name in the file. Only rows we can copy one to one.
PROFIT_LOSS_ITEMS = {
    "revenue": "Sales",
    "depreciation": "Depreciation",
    "interest_expense": "Interest",
    "pretax_income": "Profit before tax",
    "tax": "Tax",
    "net_income": "Net profit",
    "other_income": "Other Income",
}

BALANCE_SHEET_ITEMS = {
    # "Total 2" is the second Total row: total assets
    "total_assets": "Total 2",
    "total_debt": "Borrowings",
    "cash": "Cash & Bank",
    "inventory": "Inventory",
    "receivables": "Receivables",
}

#     The quarters use the same statement name and item names as the quarters of the
#     market data (QUARTER_STATEMENT), so nobody can mistake a quarter for a year.
QUARTER_ITEMS = {
    "quarterly_revenue": "Sales",
    "quarterly_net_income": "Net profit",
}

CASH_FLOW_ITEMS = {
    "operating_cash_flow": "Cash from Operating Activity",
}


# 11. Helpers: every one returns None when a number is missing
def plus(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    if first is None or second is None:
        return None
    return first + second


def minus(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    if first is None or second is None:
        return None
    return first - second


def in_rupees(crores: Decimal | None) -> Decimal | None:
    if crores is None:
        return None
    return crores * CRORE


# 11b. An empty Borrowings cell: does the file itself prove that the company has no debt?
#      Screener leaves the cell empty for a company without borrowings. Empty alone
#      proves nothing (a number can also be missing), so the balance sheet of the file
#      must prove it. Its first Total row is
#          equity share capital + reserves + borrowings + other liabilities.
#      When the other three rows add up to that Total, nothing is left for borrowings:
#      they are zero. If a row is missing or something is left over, we cannot say,
#      and the debt stays "not available".
#      Seen in real files: Bosch, Infosys and HDFC Life, three to four years each, and
#      the rows added up to the Total exactly in every one of these years.
#      The limit only allows for the rounding of the printed numbers (in Rs. crore).
ADD_UP_LIMIT_CRORE = Decimal("0.02")


def borrowings_are_zero(values: dict) -> bool:
    # the rule is only for a Borrowings row that is in the file with an empty cell.
    # A file without the row has a layout we have not seen: nothing is assumed there.
    if "Borrowings" not in values or values["Borrowings"] is not None:
        return False
    # the first "Total" row is the liabilities side ("Total 2" is the assets side)
    total = values.get("Total")
    equity = values.get("Equity Share Capital")
    reserves = values.get("Reserves")
    other = values.get("Other Liabilities")
    if total is None or equity is None or reserves is None or other is None:
        return False
    # a balance sheet without a total cannot prove anything
    if total <= 0:
        return False
    left_over = total - equity - reserves - other
    return abs(left_over) <= ADD_UP_LIMIT_CRORE


#      Helper: the year ends at which the file shows no debt at all:
#      a zero in the Borrowings cell, or an empty cell that is proven to be zero
def years_without_debt(data: ScreenerData) -> set[date]:
    result = set()
    for period in data.balance_sheet:
        values = period.values
        if values.get("Borrowings") == 0 or borrowings_are_zero(values):
            result.add(period.period_end)
    return result


# 11c. An empty Interest cell: the same question for the profit and loss account.
#      Its rows are
#          profit before tax = sales + change in inventory + other income
#                              - the seven cost rows - interest.
#      When the rows that have a number already give the profit before tax, nothing is
#      left for interest. That alone is not enough. One real file (a life insurer) has
#      borrowings in six years and an empty Interest cell in the same years, and its
#      rows still add up: the interest sits inside another cost row. So interest is
#      saved as zero only for a year that also ends without debt (see 11b).
#      An empty row counts as nothing in this sum: a software company has no raw
#      material cost, and the file leaves that cell empty.
#      Seen in real files: Infosys in three years and the life insurer in one year,
#      and the rows gave the profit before tax exactly. In all ten files we have,
#      they do so in every year.
ADDED_ROWS = ["Change in Inventory", "Other Income"]
COST_ROWS = [
    "Raw Material Cost",
    "Power and Fuel",
    "Other Mfr. Exp",
    "Employee Cost",
    "Selling and admin",
    "Other Expenses",
    "Depreciation",
]


def interest_is_zero(values: dict) -> bool:
    # only for an Interest row that is in the file with an empty cell
    if "Interest" not in values or values["Interest"] is not None:
        return False
    sales = values.get("Sales")
    profit = values.get("Profit before tax")
    if sales is None or profit is None:
        return False
    # a year without sales has no profit and loss account to prove anything with
    if sales <= 0:
        return False
    # what the rows with a number explain of the profit before tax
    explained = sales
    for label in ADDED_ROWS:
        explained = explained + (values.get(label) or Decimal("0"))
    for label in COST_ROWS:
        explained = explained - (values.get(label) or Decimal("0"))
    return abs(explained - profit) <= ADD_UP_LIMIT_CRORE


# 12. Turn the file's rows into our own records (same shape as the Yahoo records).
#     Yearly numbers only: the quarters have their own function (section 12g).
def to_financial_values(data: ScreenerData) -> list[FinancialValue]:
    result = []

    # 12a. save one number; a missing number is skipped, never saved as zero
    def save(statement: str, item: str, period_end: date, value: Decimal | None):
        if value is not None:
            result.append(
                FinancialValue(statement=statement, item=item, period_end=period_end, value=value)
            )

    # 12b. shares in crore at every year end: needed for EPS.
    #      The adjusted count comes first, so a share split does not break old years.
    shares = {}
    for period in data.balance_sheet:
        adjusted = period.values.get(ADJUSTED_SHARES_LABEL)
        count = period.values.get("No. of Equity Shares")
        if adjusted:
            shares[period.period_end] = adjusted
        elif count:
            shares[period.period_end] = count / CRORE

    # 12c. profit and loss
    no_debt = years_without_debt(data)
    for period in data.profit_loss:
        values = period.values
        for item, label in PROFIT_LOSS_ITEMS.items():
            save("income", item, period.period_end, in_rupees(values.get(label)))

        # an empty Interest cell is saved as zero interest only when the file proves it
        # (see 11c): no debt at the year end, and nothing left over in the other rows
        interest = values.get("Interest")
        if period.period_end in no_debt and interest_is_zero(values):
            interest = Decimal("0")
            save("income", "interest_expense", period.period_end, interest)

        # EBIT = profit before tax + interest - other income
        # other income is taken out, so EBIT shows the business itself
        ebit = minus(plus(values.get("Profit before tax"), interest), values.get("Other Income"))
        save("income", "ebit", period.period_end, in_rupees(ebit))

        # cost of goods sold = raw material cost - change in inventory
        # (inventory days are calculated from it)
        cost = minus(values.get("Raw Material Cost"), values.get("Change in Inventory"))
        save("income", "cost_of_goods_sold", period.period_end, in_rupees(cost))

        # EPS = net profit in crore / shares in crore = rupees per share
        net_profit = values.get("Net profit")
        share_count = shares.get(period.period_end)
        
        if net_profit is not None and share_count:
            save("income", "eps_basic", period.period_end, round_two_places(net_profit / share_count))

        # dividends are money going out, so the number is negative (same as Yahoo)
        dividend = in_rupees(values.get("Dividend Amount"))
        if dividend is not None:
            save("cashflow", "dividends_paid", period.period_end, -dividend)

    # 12d. balance sheet
    for period in data.balance_sheet:
        values = period.values
        for item, label in BALANCE_SHEET_ITEMS.items():
            save("balance", item, period.period_end, in_rupees(values.get(label)))

        # an empty Borrowings cell is saved as zero debt only when the other rows of
        # the balance sheet prove it (see 11b); otherwise the debt stays missing
        if borrowings_are_zero(values):
            save("balance", "total_debt", period.period_end, Decimal("0"))

        # equity = share capital + reserves
        equity = plus(values.get("Equity Share Capital"), values.get("Reserves"))
        save("balance", "total_equity", period.period_end, in_rupees(equity))

        # liabilities = total assets - equity
        liabilities = minus(values.get("Total 2"), equity)
        save("balance", "total_liabilities", period.period_end, in_rupees(liabilities))

        # the share count is not money, so it is not multiplied
        save("balance", "shares", period.period_end, values.get("No. of Equity Shares"))

    # 12e. cash flow
    for period in data.cash_flow:
        for item, label in CASH_FLOW_ITEMS.items():
            save("cashflow", item, period.period_end, in_rupees(period.values.get(label)))

    return result


# 12g. The quarters as records: sales and net profit of every quarter, in rupees.
#      They are a separate list on purpose. A quarter ends on a date like a year does,
#      so mixed into the yearly records every quarter would look like one more year.
def to_quarterly_values(data: ScreenerData) -> list[FinancialValue]:
    result = []
    for period in data.quarters:
        for item, label in QUARTER_ITEMS.items():
            value = in_rupees(period.values.get(label))
            # a missing number is skipped, never saved as zero
            if value is not None:
                result.append(
                    FinancialValue(
                        statement=QUARTER_STATEMENT,
                        item=item,
                        period_end=period.period_end,
                        value=value,
                    )
                )
    return result


# 13. The rows our calculations read, section by section.
#     A row that is in the file but empty is normal (a bank has no inventory).
#     A row that is not in the file at all means a layout we have not seen.
EXPECTED_ROWS = {
    "profit_loss": list(PROFIT_LOSS_ITEMS.values())
    + ["Raw Material Cost", "Change in Inventory", "Dividend Amount"],
    "balance_sheet": list(BALANCE_SHEET_ITEMS.values())
    + ["Equity Share Capital", "Reserves", "No. of Equity Shares", ADJUSTED_SHARES_LABEL],
    "cash_flow": list(CASH_FLOW_ITEMS.values()),
}

#     section name in our code -> the name the user sees in the message
SECTION_NAMES = {
    "profit_loss": "profit and loss",
    "balance_sheet": "balance sheet",
    "cash_flow": "cash flow",
}


# 14. Check the layout of a file we have just read. It returns warnings, never an error:
#     the numbers we did find are still good, the user only has to know what is missing.
def layout_warnings(data: ScreenerData) -> list[str]:
    warnings = []

    # 14a. a template version we have not tested
    if data.version not in TESTED_VERSIONS:
        found = data.version or "not stated"
        warnings.append(
            f"The file uses template version {found}. Tested versions: "
            f"{', '.join(TESTED_VERSIONS)}. Check the numbers before you rely on them."
        )

    # 14b. rows that are not in the file at all
    for section, labels in EXPECTED_ROWS.items():
        periods = getattr(data, section)
        if not periods:
            warnings.append(f"The {SECTION_NAMES[section]} section has no years.")
            continue
        # every period of a section holds the same row names
        found_labels = periods[0].values
        missing = [label for label in labels if label not in found_labels]
        if missing:
            # the second Total row is saved as "Total 2": show the name the user knows
            names = ", ".join("Total (assets)" if label == "Total 2" else label for label in missing)
            warnings.append(
                f"Rows not found in the {SECTION_NAMES[section]} section: {names}. "
                "Ratios that need them are left empty."
            )

    return warnings


# 15. Tell the user what was done with empty Borrowings and Interest cells (11b, 11c).
#     A zero that we worked out ourselves is never saved without saying so.
def years_in_words(dates: list[date]) -> str:
    word = "year" if len(dates) == 1 else "years"
    return f"{word} ended {', '.join(str(day) for day in sorted(dates))}"


def empty_cell_notes(data: ScreenerData) -> list[str]:
    notes = []

    # 15a. Borrowings
    proven = []
    not_proven = []
    for period in data.balance_sheet:
        values = period.values
        # only a Borrowings row that is in the file with an empty cell
        if "Borrowings" not in values or values["Borrowings"] is not None:
            continue
        if borrowings_are_zero(values):
            proven.append(period.period_end)
        # a year without a balance sheet total has no balance sheet at all: nothing to say
        elif values.get("Total") is not None:
            not_proven.append(period.period_end)

    if proven:
        notes.append(
            f"The Borrowings cell is empty for the {years_in_words(proven)}. "
            "The other rows of the balance sheet add up to its total, "
            "so the debt is saved as zero there."
        )
    if not_proven:
        notes.append(
            f"The Borrowings cell is empty for the {years_in_words(not_proven)}. "
            "The other rows of the balance sheet do not add up to its total, "
            "so the file gives no debt there. Market data fills it when it has the year "
            "and its sales agree with the file; otherwise debt to equity and ROCE are left empty."
        )

    # 15b. Interest
    no_debt = years_without_debt(data)
    proven = []
    not_proven = []
    for period in data.profit_loss:
        values = period.values
        # only an Interest row that is in the file with an empty cell
        if "Interest" not in values or values["Interest"] is not None:
            continue
        if period.period_end in no_debt and interest_is_zero(values):
            proven.append(period.period_end)
        # a year without sales has no profit and loss account at all: nothing to say
        elif values.get("Sales") is not None:
            not_proven.append(period.period_end)

    if proven:
        notes.append(
            f"The Interest cell is empty for the {years_in_words(proven)}. "
            "The file shows no debt at the year end and its other profit and loss rows "
            "add up to the profit before tax, so the interest is saved as zero there."
        )
    if not_proven:
        notes.append(
            f"The Interest cell is empty for the {years_in_words(not_proven)}. "
            "The file does not prove that the interest is zero there, so it gives no "
            "interest. Market data fills it when it has the year and its sales agree with "
            "the file; otherwise EBITDA margin and ROCE are left empty."
        )
    return notes
