# Finds the shareholding pattern on one page of an annual report and checks it.
# Calculation only: no database, no network, no LLM. Reading the table costs nothing.

# 1. Imports
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation


# 2. What we look for.
#    An annual report prints, in its corporate governance part, who holds the shares
#    of the company on the last day of the year:
#        Shareholding Pattern as on March 31, 2026
#        Category | No. of Equity Shares | Percentage (%)
#        Promoter and Promoter Group | 19,92,35,434 | 49.85
#        Mutual Funds | 1,61,23,549 | 4.03
#        ...
#        Total | 39,97,11,135 | 100
#    Every company names its categories in its own way, so the names are kept exactly
#    as printed. Code reads the table alone, and a table is used only when it proves
#    itself: the rows add up to the total row, the total row is 100, and when share
#    counts are printed they fit the percentages and the share count we already know.
#    A table that fails one check is left out. "Not available" is better than a
#    wrong row.


# 3. The heading of the table. Reports break words in odd places ("Shar eholding
#    pattern"), so the heading is compared without any spaces.
#    "Distribution of shareholding" alone is NOT a heading for us: under that name
#    most reports print how many holders own 1 to 5,000 shares, and so on.
HEADING = re.compile(
    r"shareholdingpattern|patternofshareholding"
    r"|categor(?:y|ies)of(?:equity)?sharehold(?:ers?|ing)"
)

#    Headings of other tables that use the same words
NOT_OUR_HEADING = ["preference", "debenture", "subsidiar", "topten", "top10"]


def squeezed(line: str) -> str:
    return "".join(line.lower().replace("|", " ").split())


def is_heading(line: str) -> bool:
    text = squeezed(line)
    if not HEADING.search(text):
        return False
    return not any(word in text for word in NOT_OUR_HEADING)


# 4. The dates printed in one line: "March 31, 2026", "31st March 2026", "31.03.2026".
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
#    31st March 2026, 31 March, 2026, 31-Mar-2026
DAY_MONTH_YEAR = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?[\s,.-]+([A-Za-z]{3,9})[\s,.-]+(\d{4})\b"
)
#    March 31, 2026
MONTH_DAY_YEAR = re.compile(
    r"\b([A-Za-z]{3,9})[\s.]+(\d{1,2})(?:st|nd|rd|th)?[\s,]+(\d{4})\b"
)
#    31.03.2026, 31/03/2026: the day comes first, the Indian way
DAY_MONTH_YEAR_IN_NUMBERS = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")


#    Helper: a date from its three parts, or None when there is no such day
def make_date(year: str, month: int | None, day: str) -> date | None:
    if month is None:
        return None
    try:
        return date(int(year), month, int(day))
    except ValueError:
        return None


def dates_in(line: str) -> list[date]:
    found = []
    for day, month, year in DAY_MONTH_YEAR.findall(line):
        found.append(make_date(year, MONTHS.get(month.lower()), day))
    for month, day, year in MONTH_DAY_YEAR.findall(line):
        found.append(make_date(year, MONTHS.get(month.lower()), day))
    for day, month, year in DAY_MONTH_YEAR_IN_NUMBERS.findall(line):
        found.append(make_date(year, int(month), day))
    # every date once, the oldest first
    return sorted({day for day in found if day is not None})


# 5. The numbers at the end of one line.
#    "Mutual Funds | 1,61,23,549 | 4.03"  ->  ("Mutual Funds", ["1,61,23,549", "4.03"])
#    A number can carry a footnote mark or a percent sign: "2,05,62,05,886*", "49.85%".
#    A dash or "Nil" that fills a whole cell of a number column means zero:
#    "Promoters | - | -". A dash at the end of a line of words does not: "Institutions -"
#    is a sub heading, not a row with 0%.
NUMBER = re.compile(r"^\d{1,3}(?:,\d{2,3})+(?:\.\d+)?$|^\d+(?:\.\d+)?$")
FOOTNOTE_MARKS = "*#^@$"
ZERO_CELLS = ["-", "–", "—", "nil"]


#    The number in one word without its marks, or None when the word is not a number
def number_text(word: str) -> str | None:
    text = word.rstrip(FOOTNOTE_MARKS).rstrip("%").rstrip(FOOTNOTE_MARKS)
    if NUMBER.match(text):
        return text
    return None


def split_row(line: str) -> tuple[str, list[str]]:
    # the cells of the line, each one as its words. A line without column borders
    # is one cell.
    cells = [cell.split() for cell in line.split("|")]
    numbers = []
    # from the right, as long as there are numbers
    while cells:
        words = cells[-1]
        if not words:
            cells.pop()
            continue
        # a dash alone in a cell behind the name
        if len(cells) > 1 and len(words) == 1 and words[0].lower() in ZERO_CELLS:
            numbers.insert(0, "0")
            cells.pop()
            continue
        text = number_text(words[-1])
        if text is None:
            break
        numbers.insert(0, text)
        words.pop()
    name = " ".join(" ".join(words) for words in cells if words)
    return name, numbers


# 6. The name of a row.
#    A number in front is the row number, not part of the name: "1 | President of India"
SERIAL = re.compile(r"^\(?(?:\d{1,2}|[A-Za-z]|[ivxIVX]{1,4})[.)]\s+|^\d{1,2}\s+(?=[A-Za-z])")
#    The characters a category name is made of. The name comes from an uploaded file
#    and is shown to the reader later, so anything else is not let through.
NAME_CHARS = re.compile(r"^[A-Za-z0-9 &,.()/\-–'’:;%+]+$")
MAX_NAME_LENGTH = 200


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    name = SERIAL.sub("", name)
    return name.rstrip(FOOTNOTE_MARKS + ": ").strip()


#    The total row ends the table: "Total", "Grand Total", "Total (A+B+C)"
TOTAL_NAME = re.compile(r"^(?:grand\s+)?total(?:\s+shareholding)?(?:\s*\([a-z0-9+ ]+\))?$")
#    A row that adds up some of the rows above it. With such rows the table cannot be
#    added up, so it is not read.
SUB_TOTAL_NAME = re.compile(r"^(?:sub[\s-]*total|total)\b")


def is_total(name: str) -> bool:
    return bool(TOTAL_NAME.match(clean_name(name).lower()))


# 7. A long name can run over two or three lines:
#        Bodies Corporate (includes Government Companies, Clearing Members,
#        Banks and Financial Institutions) | 68,704,562 | 0.96
#    The lines of text above a row are put in front of its name, but only when the
#    text clearly goes on: a bracket is still open, the line ends in a comma or a
#    joining word, or the row itself starts with a small letter. Text that stands
#    alone above a row can be anything (a sub heading, a footnote), and then we do
#    not know the name of the row: the table is not read.
#    A dash or a colon at the end is NOT a sign that the text goes on: that is how a
#    sub heading ends ("Public shareholding -", "Institutions:").
JOINING_ENDS = (",", "/", "&")
JOINING_WORDS = ["and", "or", "of", "with", "for", "the", "by", "in", "to", "including"]


def goes_on(text: str, next_name: str) -> bool:
    if text.count("(") > text.count(")"):
        return True
    if text.endswith(JOINING_ENDS):
        return True
    if text.split()[-1].lower() in JOINING_WORDS:
        return True
    return next_name[:1].islower()


#    The full name of a row, or None when the text above it does not belong to it.
#    waiting: the lines of text that stand right above the row
def full_name(waiting: list[str], name: str) -> str | None:
    if not waiting:
        return name
    text = " ".join(waiting)
    # a row of numbers alone takes its name from the lines above it
    if not name:
        return text
    if goes_on(text, name):
        return f"{text} {name}"
    return None


# 8. One row and one table that passed every check
@dataclass
class HoldingRow:
    # the name of the category, as printed
    category: str
    percent: Decimal
    # the percentage as printed: "49.85", "0"
    quote: str
    # the number of shares; None when the table prints percentages only
    shares: int | None


@dataclass
class HoldingTable:
    period_end: date
    rows: list[HoldingRow]
    # the page of the PDF file, counted from 1; filled in by the caller
    page_number: int = 0
    # the document the table was read from; filled in by the caller
    document_id: int = 0

    #    the number of shares of all rows; None when the table prints percentages only
    @property
    def total_shares(self) -> int | None:
        if any(row.shares is None for row in self.rows):
            return None
        return sum(row.shares for row in self.rows)


# 9. What came out of one table: the table, or the reason why it was refused
@dataclass
class TableResult:
    accepted: bool
    reason: str
    table: HoldingTable | None = None


def refused(reason: str) -> TableResult:
    return TableResult(accepted=False, reason=reason)


NO_TOTAL = "The table has no total row on this page"
TWO_DATES = "The heading of the table names more than one date"
UNEVEN_ROWS = "The rows of the table do not all have the same number of columns"
TEXT_BETWEEN_ROWS = "A line of text stands between the rows of the table"
NO_NAME = "A row of the table has no name"
SUB_TOTALS = "The table holds sub totals, so its rows cannot be added up"
TOO_FEW_ROWS = "The table has fewer than three rows"
TOTAL_NOT_100 = "The total row of the table is not 100"
WHOLE_PERCENTS = "The table prints whole percentages only, which is too coarse to check"
BAD_PERCENT = "A percentage of the table is not between 0 and 100"
ROWS_DO_NOT_ADD_UP = "The rows of the table do not add up to its total row"
NOT_A_SHARE_COUNT = "The column in front of the percentages is not a count of shares"
SHARES_DO_NOT_ADD_UP = "The share counts of the rows do not add up to the total row"
PERCENT_NOT_OF_SHARES = "A percentage does not fit the share count printed next to it"
NOT_THE_SHARE_COUNT = (
    "The total of the table is not the number of shares we know for the company"
)
SIZE_CLASSES = "The rows are classes of holding size, not categories of shareholders"
NO_HOLDER_WORDS = "The rows do not read like categories of shareholders"
STRANGE_NAME = "A row name holds characters a category name does not have"
SAME_NAME_TWICE = "Two rows of the table have the same name"


def not_a_known_year(period_end: date) -> str:
    return (
        f"The table is for {period_end.isoformat()}, which is not a year end we know "
        "for the company"
    )


# 10. Limits of one table
#     how many lines under the heading are searched for the total row
MAX_TABLE_LINES = 60
#     how many lines may stand between the heading and the first row (column headings)
MAX_HEADING_LINES = 6
#     how many lines a name may run over above its numbers
MAX_NAME_LINES = 3
MIN_ROWS = 3
MAX_ROWS = 40

#     A line above the first row is a column heading when it holds one of these
COLUMN_WORDS = [
    "categor", "particular", "description", "no.", "number", "shares", "%",
    "percent", "holding", "capital", "sr",
]

#     A row of the other table ("1 - 5,000", "10,001 and above") is a size class
SIZE_CLASS = re.compile(r"\d\s*(?:-|–|to)\s*\d|and above|& above|\bup\s*to\b|\bupto\b", re.I)

#     Words a category of shareholders is named with
HOLDER_WORDS = [
    "promoter", "president of india", "government", "mutual fund", "foreign",
    "institution", "corporate", "individual", "public", "insurance", "bank", "trust",
    "non-resident", "non resident", "nri", "huf", "clearing member", "investor",
]
MIN_HOLDER_ROWS = 2

#     How far the total of the table may be from the share count we know, in percent.
#     The two are counted by different people (shares held in trust are left out by
#     some), so they are near each other, not equal.
MAX_SHARE_COUNT_DIFFERENCE_PCT = Decimal("1")


#     Helper: how many digits a printed number has after the point
def decimals_of(text: str) -> int:
    if "." not in text:
        return 0
    return len(text.split(".")[1])


#     Helper: a printed number as a Decimal ("1,61,23,549" -> 16123549)
def to_decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


# 11. How many rows stand right under a heading, one after the other?
#     Only used for a heading without a total row under it.
def rows_under_heading(page_lines: list[str], start: int, last_line: int) -> int:
    rows = 0
    heading_lines = 0
    for position in range(start + 1, last_line):
        line = page_lines[position]
        is_row = bool(split_row(line)[1]) and not dates_in(line)
        if is_row:
            rows += 1
        elif rows:
            # the first line of text after the rows ends them
            break
        else:
            heading_lines += 1
            if heading_lines > MAX_HEADING_LINES:
                break
    return rows


#     Read the lines of one table: from the heading down to the total row.
#     Returns (rows, total): every row and the total row as (name, numbers).
#     Returns a TableResult when the table is refused, and None when no table stands
#     under the heading (a sentence that only names the pattern).
def read_lines(page_lines: list[str], start: int):
    # 11a. the total row ends the table and says how many number columns it has
    last_line = min(len(page_lines), start + 1 + MAX_TABLE_LINES)
    total_position = None
    for position in range(start + 1, last_line):
        name, numbers = split_row(page_lines[position])
        if numbers and is_total(name):
            total_position = position
            total = numbers
            break

    # 11b. no total row. Some rows right under the heading: a table we cannot check.
    #      No rows: a sentence that only names the pattern.
    if total_position is None:
        if rows_under_heading(page_lines, start, last_line) >= MIN_ROWS:
            return refused(NO_TOTAL)
        return None

    # 11c. the lines between the heading and the total row
    rows = []
    waiting = []         # lines of text that can be the first part of the next name
    heading_lines = 0
    last_heading = None  # the column heading that stands right above the first row
    for position in range(start + 1, total_position):
        line = page_lines[position]
        name, numbers = split_row(line)
        is_row = bool(numbers) and not dates_in(line)

        # above the first row: column headings, and a line with the date
        if not rows and not is_row:
            heading_lines += 1
            if heading_lines > MAX_HEADING_LINES:
                return None
            has_column_word = any(word in line.lower() for word in COLUMN_WORDS)
            if dates_in(line) or has_column_word:
                # text above a column heading is not the start of a name
                last_heading = line
                waiting = []
                continue
            waiting.append(line)
            if len(waiting) > MAX_NAME_LINES:
                return None
            continue

        # a line of text between the rows
        if not is_row:
            waiting.append(line)
            if len(waiting) > MAX_NAME_LINES:
                return refused(TEXT_BETWEEN_ROWS)
            continue

        # a row
        if len(numbers) != len(total):
            return refused(UNEVEN_ROWS)
        # The first name must stand in the row itself or in plain text above it. A
        # line with a heading word that runs on into the first row ("... and holding" /
        # "more than 5%) | 100 | 50.00") was taken as a column heading above, and
        # the name would lose its first part without anyone seeing it.
        if not rows and not waiting and last_heading is not None and goes_on(last_heading, name):
            return refused(TEXT_BETWEEN_ROWS)
        name = full_name(waiting, name)
        if name is None:
            return refused(TEXT_BETWEEN_ROWS)
        if not name:
            return refused(NO_NAME)
        waiting = []
        rows.append((name, numbers))
        if len(rows) > MAX_ROWS:
            return refused(UNEVEN_ROWS)

    if not rows:
        return None
    # text between the last row and the total row belongs to no row
    if waiting:
        return refused(TEXT_BETWEEN_ROWS)
    return rows, total


# 12. Check the names of the rows. Returns the reason for a refusal, or None.
def check_names(names: list[str]) -> str | None:
    for name in names:
        if SUB_TOTAL_NAME.match(name.lower()):
            return SUB_TOTALS
        if SIZE_CLASS.search(name):
            return SIZE_CLASSES
        if not NAME_CHARS.match(name) or len(name) > MAX_NAME_LENGTH:
            return STRANGE_NAME
        if not any(letter.isalpha() for letter in name):
            return STRANGE_NAME
    if len({name.lower() for name in names}) < len(names):
        return SAME_NAME_TWICE
    holder_rows = 0
    for name in names:
        if any(word in name.lower() for word in HOLDER_WORDS):
            holder_rows += 1
    if holder_rows < MIN_HOLDER_ROWS:
        return NO_HOLDER_WORDS
    return None


# 13. Check the percentages. Returns the reason for a refusal, or None.
#     quotes: the percentage of every row as printed; total: the one of the total row
def check_percents(quotes: list[str], total: str) -> str | None:
    if to_decimal(total) != Decimal("100"):
        return TOTAL_NOT_100
    percents = [to_decimal(quote) for quote in quotes]
    for percent in percents:
        if percent is None or percent < 0 or percent > 100:
            return BAD_PERCENT

    # whole percentages hide every small row: a table like that cannot be checked
    digits = max(decimals_of(quote) for quote in quotes)
    if digits == 0:
        return WHOLE_PERCENTS

    # every printed percentage is rounded, so the sum may be off by half of the last
    # printed digit for every row, and not by more
    allowed = Decimal(len(quotes)) * Decimal(1).scaleb(-digits) / 2
    if abs(sum(percents) - Decimal("100")) > allowed:
        return ROWS_DO_NOT_ADD_UP
    return None


# 14. Check the share counts against the percentages and against the share count
#     we already know. Returns the reason for a refusal, or None.
#     known_count: the number of shares of the company at that year end, or None
def check_shares(
    counts: list[str], total: str, quotes: list[str], known_count: Decimal | None
) -> str | None:
    # a count of shares is a whole number
    if any("." in count for count in counts + [total]):
        return NOT_A_SHARE_COUNT
    shares = [int(to_decimal(count)) for count in counts]
    total_shares = int(to_decimal(total))
    if total_shares <= 0:
        return NOT_A_SHARE_COUNT
    if sum(shares) != total_shares:
        return SHARES_DO_NOT_ADD_UP

    # every percentage is the share count of its row divided by the total. One unit
    # of the last printed digit is allowed: some reports round, some cut off.
    digits = max(decimals_of(quote) for quote in quotes)
    allowed = Decimal(1).scaleb(-digits)
    for count, quote in zip(shares, quotes):
        exact = Decimal(count) * 100 / Decimal(total_shares)
        if abs(to_decimal(quote) - exact) > allowed:
            return PERCENT_NOT_OF_SHARES

    # the tie to the company: the total is the share count we know for that year
    if known_count is not None and known_count > 0:
        difference = abs(Decimal(total_shares) - known_count) * 100 / known_count
        if difference > MAX_SHARE_COUNT_DIFFERENCE_PCT:
            return NOT_THE_SHARE_COUNT
    return None


# 15. Read the table under one heading.
#     start: the position of the heading line in page_lines
#     known_years: the year ends we know for the company
#     known_shares: {year end: number of shares} as far as we know it
#     Returns None when no table stands under the heading.
def read_table_at(
    page_lines: list[str],
    start: int,
    known_years: list[date],
    known_shares: dict[date, Decimal],
) -> TableResult | None:
    # 15a. the date: in the heading, or in a line between the heading and the first row.
    #      A heading without a date is not looked at any further: a table we cannot
    #      put a date on is of no use, and it is often another table (the schedule of
    #      an insurer with two years next to each other).
    dates = set(dates_in(page_lines[start]))
    for position in range(start + 1, min(len(page_lines), start + 1 + MAX_HEADING_LINES)):
        line = page_lines[position]
        if split_row(line)[1] and not dates_in(line):
            break
        dates.update(dates_in(line))
    if not dates:
        return None

    # 15b. the lines of the table
    lines = read_lines(page_lines, start)
    if lines is None or isinstance(lines, TableResult):
        return lines
    rows, total = lines
    if len(dates) > 1:
        return refused(TWO_DATES)
    period_end = dates.pop()
    if period_end not in known_years:
        return refused(not_a_known_year(period_end))

    # 15c. the rows
    if len(rows) < MIN_ROWS:
        return refused(TOO_FEW_ROWS)
    names = [clean_name(name) for name, _ in rows]
    reason = check_names(names)
    if reason is not None:
        return refused(reason)

    # 15d. the last column is the percentage
    quotes = [numbers[-1] for _, numbers in rows]
    reason = check_percents(quotes, total[-1])
    if reason is not None:
        return refused(reason)

    # 15e. the column in front of it, when there is one, is the number of shares
    shares = [None] * len(rows)
    if len(total) > 1:
        counts = [numbers[-2] for _, numbers in rows]
        reason = check_shares(counts, total[-2], quotes, known_shares.get(period_end))
        if reason is not None:
            return refused(reason)
        shares = [int(to_decimal(count)) for count in counts]

    table = HoldingTable(period_end=period_end, rows=[])
    for name, quote, count in zip(names, quotes, shares):
        table.rows.append(
            HoldingRow(category=name, percent=to_decimal(quote), quote=quote, shares=count)
        )
    return TableResult(accepted=True, reason="", table=table)


# 16. Every shareholding table on one page.
#     page_lines: the lines of the page as they were printed (no repeated lines)
#     Returns [] for a page without such a table: almost every page of a report.
def read_page_tables(
    page_lines: list[str], known_years: list[date], known_shares: dict[date, Decimal]
) -> list[TableResult]:
    results = []
    for position, line in enumerate(page_lines):
        if not is_heading(line):
            continue
        result = read_table_at(page_lines, position, known_years, known_shares)
        if result is None:
            continue
        # two headings above one table (a title and a sentence) give the same table
        # twice: it is kept once
        seen_before = False
        for other in results:
            if result.accepted and other.accepted and same_table(result.table, other.table):
                seen_before = True
        if not seen_before:
            results.append(result)
    return results


# 17. Are two tables the same, row by row?
def same_table(first: HoldingTable, second: HoldingTable) -> bool:
    if first.period_end != second.period_end:
        return False
    one = [(row.category, row.percent, row.shares) for row in first.rows]
    two = [(row.category, row.percent, row.shares) for row in second.rows]
    return one == two


# 18. The saved rows of one company as tables, the newest date first.
#     saved_rows: rows of the table "shareholding_rows", ordered by date and position
def tables_from_rows(saved_rows: list) -> list[HoldingTable]:
    tables = {}
    for saved in saved_rows:
        table = tables.get(saved.period_end)
        if table is None:
            table = HoldingTable(
                period_end=saved.period_end, rows=[],
                page_number=saved.page_number, document_id=saved.document_id,
            )
            tables[saved.period_end] = table
        table.rows.append(
            HoldingRow(
                category=saved.category, percent=saved.percent,
                quote=saved.quote, shares=saved.shares,
            )
        )
    return sorted(tables.values(), key=lambda table: table.period_end, reverse=True)
