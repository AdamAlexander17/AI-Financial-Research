# Tests for the reader of the shareholding pattern (one page -> checked table).
# Calculation only: no database, no network, no LLM.
# The pages are SAMPLE pages (test data). They copy the ways real annual reports print
# the table; the companies and the numbers are made up.
from datetime import date
from decimal import Decimal

import pytest

from app.services import shareholding_service
from app.services.shareholding_service import (
    dates_in,
    is_heading,
    read_page_tables,
    split_row,
)

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
KNOWN_YEARS = [FY26, FY25]
#    the number of shares we know for the sample company at the year end
KNOWN_SHARES = {FY26: Decimal("1000000")}

# 1. The table with share counts and column borders. The table of holding sizes stands
#    right above it, as in a real report: it must not be read.
SHARES_PAGE = [
    "Distribution of Shareholding as on March 31, 2026",
    "Share holding Nominal Value (Rs.) | Number of Shareholders | % to Total Numbers",
    "Up | To 5,000 | 2,08,123 | 98.97",
    "5,001 To 10,000 | 1,118 | 0.53",
    "10,001 and Above | 1,051 | 0.50",
    "Total | 2,10,292 | 100",
    "Shareholding Pattern as on March 31, 2026",
    "Category | No. of Equity Shares of face value of Re. 1 each | Percentage (%)",
    "Promoter and Promoter Group | 5,00,000 | 50.00",
    "Mutual Funds | 2,00,000 | 20.00",
    "Foreign Portfolio Investors | 1,50,000 | 15.00",
    "Individuals | 1,49,990 | 15.00",
    "Clearing Members/House | 10 | 0",
    "Total | 10,00,000 | 100",
    "Corporate Overview Statutory Reports Financial Statements",
]

# 2. The table with percentages only and a row number in front of every name
PERCENT_PAGE = [
    "Shareholding Pattern as on 31st March 2026",
    "Sr.\\ No. | Description | % of Total Shares",
    "1 | President of India | 55.03",
    "2 | Non-residents (FIIs/OCBs/NRIs/GDRs) | 12.49",
    "3 | Mutual Funds & UTI | 13.57",
    "4 | Private Corporate Bodies | 0.61",
    "5 | Banks/ FIs/ Insurance Cos., etc. | 12.44",
    "6 | Others (including Resident Individuals) | 5.86",
    "Total | 100.00",
    "Top Ten Shareholders as on 31st March 2026",
    "Sr.\\ No. | Description | % of Total Shares",
    "1 | President of India | 55.03",
    "2 | Sample Insurance Corporation | 8.70",
]

# 3. A name over two lines above a line with the numbers alone, and a footnote mark
#    behind a share count
LONG_NAME_PAGE = [
    "CATEGORIES OF SHAREHOLDERS AS ON MARCH 31, 2026",
    "Category of Shareholders | Number of Shares | % to Share Capital",
    "Promoters | 0 | 0",
    "ADS | 1,30,000* | 13.00",
    "Financial Institutions, Banks, Mutual Funds, Central Government, NBFC registered with",
    "RBI and Qualified Institutional Buyer",
    "5,70,000 57.00",
    "Resident Individuals | 3,00,000 | 30.00",
    "Total | 10,00,000 | 100.00",
    "*1 (one) ADS represents 3 (three) equity shares",
]

# 4. A heading with a broken word, share counts grouped by thousands, and a name whose
#    bracket closes on the line of the numbers
BRACKET_PAGE = [
    "Shar eholding pattern of Sample Bank at March 31, 2026",
    "Shareholder Category | No. of Shares | % holding",
    "Sample Trust Company (Depositary for ADS holders) | 180,000 | 18.00",
    "FIIs/FPIs | 345,000 | 34.50",
    "Bodies Corporate (includes Government Companies, Clearing Members,",
    "Banks and Financial Institutions) | 9,600 | 0.96",
    "Mutual Funds | 465,400 | 46.54",
    "Total | 1,000,000 | 100.00",
]

# 5. The heading is a sentence, the date has the day first, and only some rows have
#    column borders
SENTENCE_PAGE = [
    "Distribution of Shareholding",
    "Details about the pattern of shareholding across various categories as on 31 March 2026:",
    "Category % to Capital",
    "Promoter and Promoter Group 54.70",
    "Foreign Institutional Investor/Foreign Portfolio Investor 21.33",
    "Mutual Fund 8.76",
    "Corporates 7.32",
    "Residents and Non-residents individuals | 7.46",
    "Others 0.43",
    "Total | 100",
    "54.70%",
    "21.33%",
]


# Helper: the one accepted table of a page
def one_table(page_lines, known_shares=None):
    results = read_page_tables(page_lines, KNOWN_YEARS, known_shares or {})
    assert [result.accepted for result in results] == [True], [r.reason for r in results]
    return results[0].table


# Helper: the one refusal of a page
def one_refusal(page_lines, known_shares=None) -> str:
    results = read_page_tables(page_lines, KNOWN_YEARS, known_shares or {})
    assert [result.accepted for result in results] == [False]
    assert results[0].table is None
    return results[0].reason


# Helper: a copy of a page with one line replaced
def with_line(page_lines, old: str, new: str) -> list[str]:
    assert old in page_lines
    return [new if line == old else line for line in page_lines]


# 6. The table with share counts: every row with its name, its count and its percentage
def test_table_with_share_counts_is_read():
    table = one_table(SHARES_PAGE, KNOWN_SHARES)

    assert table.period_end == FY26
    assert [(row.category, row.shares, row.quote) for row in table.rows] == [
        ("Promoter and Promoter Group", 500000, "50.00"),
        ("Mutual Funds", 200000, "20.00"),
        ("Foreign Portfolio Investors", 150000, "15.00"),
        ("Individuals", 149990, "15.00"),
        ("Clearing Members/House", 10, "0"),
    ]
    assert table.rows[0].percent == Decimal("50.00")
    assert table.rows[4].percent == Decimal("0")
    assert table.total_shares == 1000000


# 7. The table of holding sizes above it is not a shareholding pattern: its heading is
#    never taken, so the page gives exactly one table
def test_the_size_table_is_not_a_heading():
    assert not is_heading("Distribution of Shareholding as on March 31, 2026")
    assert is_heading("Shareholding Pattern as on March 31, 2026")
    assert len(read_page_tables(SHARES_PAGE, KNOWN_YEARS, KNOWN_SHARES)) == 1


# 8. Percentages only: the row number is not part of the name, and there is no share count
def test_table_with_percentages_only_is_read():
    table = one_table(PERCENT_PAGE)

    assert [(row.category, row.quote) for row in table.rows] == [
        ("President of India", "55.03"),
        ("Non-residents (FIIs/OCBs/NRIs/GDRs)", "12.49"),
        ("Mutual Funds & UTI", "13.57"),
        ("Private Corporate Bodies", "0.61"),
        ("Banks/ FIs/ Insurance Cos., etc.", "12.44"),
        ("Others (including Resident Individuals)", "5.86"),
    ]
    assert all(row.shares is None for row in table.rows)
    assert table.total_shares is None


# 9. The list of the ten largest holders under it is not read: the table ends at its total row
def test_the_table_ends_at_its_total_row():
    table = one_table(PERCENT_PAGE)

    assert "Sample Insurance Corporation" not in [row.category for row in table.rows]
    assert not is_heading("Top Ten Shareholders as on 31st March 2026")


# 10. A name over two lines above the numbers, and a footnote mark behind a count
def test_a_name_over_two_lines_above_its_numbers():
    table = one_table(LONG_NAME_PAGE, KNOWN_SHARES)

    by_name = {row.category: row for row in table.rows}
    long_name = (
        "Financial Institutions, Banks, Mutual Funds, Central Government, NBFC "
        "registered with RBI and Qualified Institutional Buyer"
    )
    assert by_name[long_name].shares == 570000
    assert by_name[long_name].quote == "57.00"
    assert by_name["ADS"].shares == 130000
    assert by_name["Promoters"].shares == 0
    assert len(table.rows) == 4


# 11. A broken word in the heading, and a name whose bracket closes on the next line
def test_a_broken_heading_and_a_name_with_an_open_bracket():
    table = one_table(BRACKET_PAGE, KNOWN_SHARES)

    names = [row.category for row in table.rows]
    assert names[2] == (
        "Bodies Corporate (includes Government Companies, Clearing Members, "
        "Banks and Financial Institutions)"
    )
    assert table.rows[2].shares == 9600
    assert table.total_shares == 1000000


# 12. A sentence as the heading, the day first in the date, rows with and without borders
def test_a_sentence_heading_with_the_day_first():
    table = one_table(SENTENCE_PAGE)

    assert table.period_end == FY26
    assert [(row.category, row.quote) for row in table.rows] == [
        ("Promoter and Promoter Group", "54.70"),
        ("Foreign Institutional Investor/Foreign Portfolio Investor", "21.33"),
        ("Mutual Fund", "8.76"),
        ("Corporates", "7.32"),
        ("Residents and Non-residents individuals", "7.46"),
        ("Others", "0.43"),
    ]


# 13. The dates a heading can print
@pytest.mark.parametrize(
    "line",
    [
        "Shareholding Pattern as on March 31, 2026",
        "Shareholding Pattern as on 31st March 2026",
        "Shareholding Pattern as at 31 March, 2026",
        "SHAREHOLDING PATTERN AS ON MARCH 31, 2026",
        "Shareholding pattern as on 31.03.2026",
        "Shareholding pattern as on 31/03/2026",
        "Shareholding pattern as on 31-Mar-2026",
    ],
)
def test_dates_in_a_heading(line):
    assert dates_in(line) == [FY26]


def test_lines_without_a_date_and_with_two_dates():
    assert dates_in("Category | No. of Equity Shares | Percentage (%)") == []
    assert dates_in("in the financial year 2025-26") == []
    # the 31st of June does not exist
    assert dates_in("as on June 31, 2026") == []
    assert dates_in("as on March 31, 2026 and March 31, 2025") == [FY25, FY26]


# 14. The numbers at the end of a line, with their marks taken off
def test_split_row():
    assert split_row("Mutual Funds | 1,61,23,549 | 4.03") == ("Mutual Funds", ["1,61,23,549", "4.03"])
    assert split_row("ADS | 2,05,62,05,886* | 13.36%") == ("ADS", ["2,05,62,05,886", "13.36"])
    assert split_row("4,33,46,60,585 28.16") == ("", ["4,33,46,60,585", "28.16"])
    # a dash or "Nil" in a number column means zero
    assert split_row("Promoters | - | Nil") == ("Promoters", ["0", "0"])
    # a line of words has no numbers; a unit in brackets is not a number
    assert split_row("Category | No. of Equity Shares | Percentage (%)") == (
        "Category No. of Equity Shares Percentage (%)", [],
    )
    # a comma at the end of a word is not a number ("31," in a date)
    assert split_row("as on March 31,") == ("as on March 31,", [])


# 15. The row number in front of a name is taken off; the name itself is kept as printed
@pytest.mark.parametrize(
    "printed, name",
    [
        ("1 President of India", "President of India"),
        ("a) NSDL", "NSDL"),
        ("(i) Mutual Funds", "Mutual Funds"),
        ("A. Promoters", "Promoters"),
        ("Individuals:", "Individuals"),
        ("ADS*", "ADS"),
        ("NRIs/Foreign Nationals/OCBs", "NRIs/Foreign Nationals/OCBs"),
    ],
)
def test_clean_name(printed, name):
    assert shareholding_service.clean_name(printed) == name


# 16. Headings of other tables that use the same words are not ours
def test_headings_of_other_tables():
    assert is_heading("Categories of Shareholders as on March 31, 2026")
    assert is_heading("Category of shareholding as at March 31, 2026")
    assert not is_heading("Shareholding pattern of preference shares as on March 31, 2026")
    assert not is_heading("Shareholding pattern of the subsidiary as on March 31, 2026")
    assert not is_heading("Top ten shareholders as on March 31, 2026")


# 17. A sentence that only names the pattern is not a table: no result and no note
def test_a_sentence_without_a_table_gives_nothing():
    page = [
        "The shareholding pattern as on March 31, 2026 is available on the website of the Company.",
        "Any change in the shareholding pattern needs prior approval.",
        "The Board met six times during the year.",
    ]
    assert read_page_tables(page, KNOWN_YEARS, {}) == []


#     A heading without a date is not looked at: a table we cannot put a date on is of
#     no use. This is the schedule of an insurer, with two years next to each other.
def test_a_heading_without_a_date_gives_nothing():
    page = [
        "Shareholder | As at March 31, 2026 | As at March 31, 2025",
        "Number of Shares | % of Holding | Number of Shares | % of Holding",
        "Schedule 5A | PATTERN OF SHAREHOLDING",
        "(As certified by the Management)",
        "Promoters :",
        "Indian :",
        "Sample Bank Limited | 1,083,342,272 | 50.21% | 1,083,342,272 | 50.32%",
        "a. | Indian : | 585,085,783 | 27.11% | 528,657,158 | 24.55%",
        "b. | Foreign : | 489,391,481 | 22.68% | 540,988,757 | 25.13%",
        "Total | 2,157,819,536 | 100.00% | 2,152,988,187 | 100.00%",
    ]
    assert is_heading(page[2])
    assert read_page_tables(page, KNOWN_YEARS, {}) == []


# 18. The rows must add up to the total row
def test_rows_that_do_not_add_up_are_refused():
    page = with_line(PERCENT_PAGE, "4 | Private Corporate Bodies | 0.61", "4 | Private Corporate Bodies | 0.91")
    assert one_refusal(page) == shareholding_service.ROWS_DO_NOT_ADD_UP


#     Rounding is allowed: six rows printed with two digits may be off by 0.03 in all
def test_a_rounding_difference_is_allowed():
    page = with_line(PERCENT_PAGE, "4 | Private Corporate Bodies | 0.61", "4 | Private Corporate Bodies | 0.63")
    assert one_table(page).rows[3].quote == "0.63"

    page = with_line(PERCENT_PAGE, "4 | Private Corporate Bodies | 0.61", "4 | Private Corporate Bodies | 0.65")
    assert one_refusal(page) == shareholding_service.ROWS_DO_NOT_ADD_UP


# 19. The total row must be 100
def test_a_total_that_is_not_100_is_refused():
    page = with_line(PERCENT_PAGE, "Total | 100.00", "Total | 99.00")
    assert one_refusal(page) == shareholding_service.TOTAL_NOT_100


# 20. A table without a total row cannot be checked
def test_a_table_without_a_total_row_is_refused():
    page = [line for line in PERCENT_PAGE if not line.startswith("Total")]
    assert one_refusal(page) == shareholding_service.NO_TOTAL


# 21. Whole percentages hide every small row
def test_whole_percentages_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 55",
        "Mutual Funds | 25",
        "Individuals | 20",
        "Total | 100",
    ]
    assert one_refusal(page) == shareholding_service.WHOLE_PERCENTS


# 22. Two dates in the heading: the table has two columns of years, which is not read
def test_a_heading_with_two_dates_is_refused():
    page = with_line(
        PERCENT_PAGE,
        "Shareholding Pattern as on 31st March 2026",
        "Shareholding Pattern as on 31st March 2026 and 31st March 2025",
    )
    assert one_refusal(page) == shareholding_service.TWO_DATES


# 23. The date must be a year end we know for the company, to the day
def test_a_date_we_do_not_know_is_refused():
    page = with_line(
        PERCENT_PAGE,
        "Shareholding Pattern as on 31st March 2026",
        "Shareholding Pattern as on 30th September 2026",
    )
    reason = one_refusal(page)
    assert "2026-09-30" in reason
    assert "not a year end we know" in reason


# 24. Classes of holding size under our heading are not categories of shareholders
def test_size_classes_under_the_heading_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "1 - 5,000 shares | 30.00",
        "5,001 and above | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.SIZE_CLASSES


# 25. A table with sub totals cannot be added up
def test_sub_totals_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total Public Shareholding | 50.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.SUB_TOTALS


# 26. A line of text that stands alone between the rows can be anything: the name of
#     the row under it is not known, so the table is not read
def test_text_between_the_rows_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Public shareholding",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


#     The same for text between the last row and the total row
def test_text_above_the_total_row_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "See the note below",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


# 27. A row of numbers alone, with no text above it, has no name
def test_a_row_without_a_name_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.NO_NAME


# 28. Every row has as many numbers as the total row
def test_rows_with_another_number_of_columns_are_refused():
    page = with_line(SHARES_PAGE, "Mutual Funds | 2,00,000 | 20.00", "Mutual Funds | 20.00")
    assert one_refusal(page, KNOWN_SHARES) == shareholding_service.UNEVEN_ROWS


# 29. The share counts must add up to the total row, to the share
def test_share_counts_that_do_not_add_up_are_refused():
    page = with_line(SHARES_PAGE, "Mutual Funds | 2,00,000 | 20.00", "Mutual Funds | 2,00,001 | 20.00")
    assert one_refusal(page, KNOWN_SHARES) == shareholding_service.SHARES_DO_NOT_ADD_UP


# 30. Every percentage must be the share count of its row divided by the total.
#     Here two rows are swapped in the percentage column: the sum is still 100.
def test_a_percentage_that_does_not_fit_its_share_count_is_refused():
    page = with_line(SHARES_PAGE, "Mutual Funds | 2,00,000 | 20.00", "Mutual Funds | 2,00,000 | 15.00")
    page = with_line(page, "Foreign Portfolio Investors | 1,50,000 | 15.00", "Foreign Portfolio Investors | 1,50,000 | 20.00")
    assert one_refusal(page, KNOWN_SHARES) == shareholding_service.PERCENT_NOT_OF_SHARES


# 31. The total of the table must be the share count we know for the company:
#     the table of another company (or of another class of shares) is not taken
def test_a_total_that_is_not_the_known_share_count_is_refused():
    assert one_refusal(SHARES_PAGE, {FY26: Decimal("2500000")}) == shareholding_service.NOT_THE_SHARE_COUNT


#     A small difference is normal (shares held in trust are counted or not): 1% is allowed
def test_a_share_count_near_the_known_one_is_accepted():
    assert one_table(SHARES_PAGE, {FY26: Decimal("1009000")}).total_shares == 1000000
    assert one_refusal(SHARES_PAGE, {FY26: Decimal("1011000")}) == shareholding_service.NOT_THE_SHARE_COUNT


#     When we know no share count for that year, the other checks decide alone
def test_without_a_known_share_count_the_other_checks_decide():
    assert one_table(SHARES_PAGE, {FY25: Decimal("5")}).total_shares == 1000000


# 32. The column in front of the percentages must be a count of shares
def test_a_column_that_is_not_a_share_count_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of holders | % of shares",
        "Promoters | 0.10 | 50.00",
        "Mutual Funds | 0.90 | 30.00",
        "Individuals | 99.00 | 20.00",
        "Total | 100.00 | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.NOT_A_SHARE_COUNT


# 33. Rows that do not read like categories of shareholders are refused
def test_rows_without_holder_words_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "North | 50.00",
        "South | 30.00",
        "West | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.NO_HOLDER_WORDS


# 34. A real pattern has several categories
def test_a_table_with_two_rows_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 75.00",
        "Public | 25.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TOO_FEW_ROWS


# 35. A name comes from an uploaded file and is shown to the reader later: characters
#     a category name does not have are not let through
def test_a_name_with_strange_characters_is_refused():
    page = with_line(PERCENT_PAGE, "3 | Mutual Funds & UTI | 13.57", "3 | Mutual Funds <b>UTI</b> | 13.57")
    assert one_refusal(page) == shareholding_service.STRANGE_NAME


def test_the_same_name_twice_is_refused():
    page = with_line(PERCENT_PAGE, "4 | Private Corporate Bodies | 0.61", "4 | President of India | 0.61")
    assert one_refusal(page) == shareholding_service.SAME_NAME_TWICE


# 36. A percentage above 100 is not a percentage of the shares
def test_a_percentage_above_100_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 150.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.BAD_PERCENT


# 37. Two headings above one table (a title and a sentence) give the table once
def test_two_headings_above_one_table_give_it_once():
    page = ["Shareholding Pattern", "The shareholding pattern as on 31st March 2026 is given below:"] + PERCENT_PAGE[1:]
    results = read_page_tables(page, KNOWN_YEARS, {})
    assert [result.accepted for result in results] == [True]


# 38. The saved rows of a company come back as tables, the newest date first
class SavedRow:
    def __init__(self, period_end, position, category, percent, shares, page_number):
        self.period_end = period_end
        self.position = position
        self.category = category
        self.percent = Decimal(percent)
        self.quote = percent
        self.shares = shares
        self.page_number = page_number
        self.document_id = 7


def test_tables_from_rows():
    saved = [
        SavedRow(FY26, 0, "Promoters", "50.00", 500, 86),
        SavedRow(FY26, 1, "Public", "50.00", 500, 86),
        SavedRow(FY25, 0, "Promoters", "51.00", None, 85),
        SavedRow(FY25, 1, "Public", "49.00", None, 85),
    ]
    tables = shareholding_service.tables_from_rows(saved)

    assert [table.period_end for table in tables] == [FY26, FY25]
    assert [(table.page_number, table.document_id) for table in tables] == [(86, 7), (85, 7)]
    assert [row.category for row in tables[0].rows] == ["Promoters", "Public"]
    assert tables[0].total_shares == 1000
    assert tables[1].total_shares is None
    assert shareholding_service.tables_from_rows([]) == []


# 39. A dash that fills a cell of a number column is zero. A dash at the end of a line
#     of words is not: that line is a sub heading, not a row with 0%.
def test_a_dash_is_zero_only_in_a_cell_of_its_own():
    assert split_row("Promoters | - | -") == ("Promoters", ["0", "0"])
    assert split_row("Public shareholding -") == ("Public shareholding -", [])
    assert split_row("Promoters - -") == ("Promoters - -", [])
    assert split_row("-") == ("-", [])


def test_a_first_row_of_dashes_is_read_as_zero():
    page = with_line(LONG_NAME_PAGE, "Promoters | 0 | 0", "Promoters | - | -")
    table = one_table(page, KNOWN_SHARES)

    assert (table.rows[0].category, table.rows[0].shares, table.rows[0].quote) == ("Promoters", 0, "0")


def test_a_sub_heading_with_a_dash_is_not_a_row():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Public shareholding -",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


# 40. A line of text between the heading and the column headings (a note) is not the
#     start of a name: the table is read
def test_a_note_above_the_column_headings_is_not_part_of_a_name():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Nominal value of each share: Re. 1/-",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert [row.category for row in one_table(page).rows] == ["Promoters", "Mutual Funds", "Individuals"]


# 41. The first name must not start in a line that reads like a column heading: here
#     "holding" makes the first half of the name look like one, and the row would be
#     saved as "more than 5%)". The table is refused instead.
def test_a_first_name_that_starts_in_a_heading_like_line_is_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters and persons acting in concert (each holding",
        "more than 5%) | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


# 42. A heading with a date and no table under it: rows of another table further down
#     the page do not make it "a table without a total row"
def test_rows_far_below_a_sentence_are_not_its_table():
    page = [
        "The shareholding pattern as on March 31, 2026 is given in the annual return.",
        "The Board met six times during the year.",
        "Attendance of the directors:",
        "Sample Director One | 6 | 6",
        "The audit committee met four times.",
        "Sample Director Two | 4 | 4",
        "Sample Director Three | 4 | 3",
    ]
    assert read_page_tables(page, KNOWN_YEARS, {}) == []


#     Three rows right under the heading and no total row: that is a table we cannot check
def test_rows_right_under_the_heading_without_a_total_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "The Board met six times during the year.",
    ]
    assert one_refusal(page) == shareholding_service.NO_TOTAL


#     The same with a colon: a sub heading above a row does not become part of its name
def test_a_sub_heading_with_a_colon_is_not_part_of_a_name():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Institutions:",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


# 43. When does the text above a row go on into its name?
@pytest.mark.parametrize(
    "text, name, expected",
    [
        ("Bodies Corporate (includes Government Companies", "Banks and Financial Institutions)", True),
        ("Financial Institutions, Banks,", "Mutual Funds", True),
        ("Foreign Institutional Investors/", "Foreign Portfolio Investors", True),
        ("Shares held by", "Custodians", True),
        ("Financial Institutions", "and Banks", True),
        ("Public shareholding", "Mutual Funds", False),
        ("Public shareholding -", "Mutual Funds", False),
        ("Institutions:", "Mutual Funds", False),
        ("(As certified by the Management)", "Promoters", False),
    ],
)
def test_goes_on(text, name, expected):
    assert shareholding_service.goes_on(text, name) is expected


# 44. The date of the next table on the page does not leak into ours: only the heading
#     and the lines above the first row are looked at for the date
def test_the_date_of_the_next_table_is_not_taken():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
        "Shareholding of the directors as on March 31, 2025",
    ]
    assert one_table(page).period_end == FY26


# 45. A first name over two lines, in plain words above the row, is read whole
def test_a_first_name_over_two_lines_is_read_whole():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoter and Promoter Group (with persons acting in",
        "concert) | 50.00",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_table(page).rows[0].category == "Promoter and Promoter Group (with persons acting in concert)"


# 46. One row that reads like a holder is not enough: two are asked for
def test_one_row_with_a_holder_word_is_not_enough():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "North | 30.00",
        "South | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.NO_HOLDER_WORDS


# 47. A dash behind the words of a cell is not zero either, also when the line has
#     column borders: "Public shareholding | Institutions -" is a sub heading. Read as
#     a row it would add "Public shareholding 0%" to the table.
def test_a_dash_behind_words_in_a_cell_is_not_zero():
    assert split_row("Public shareholding | Institutions -") == (
        "Public shareholding Institutions -", []
    )
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Public shareholding | Institutions -",
        "Mutual Funds | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS


# 48. A name runs over at most three lines above the line with its numbers. More
#     lines of text between two rows are not a name, also when a bracket is still open.
def test_too_many_lines_of_text_between_rows_are_refused():
    page = [
        "Shareholding Pattern as on March 31, 2026",
        "Category | % of Total Shares",
        "Promoters | 50.00",
        "Bodies Corporate (includes Government Companies,",
        "Clearing Members,",
        "Banks,",
        "Financial Institutions and",
        "Trusts) | 30.00",
        "Individuals | 20.00",
        "Total | 100.00",
    ]
    assert one_refusal(page) == shareholding_service.TEXT_BETWEEN_ROWS

    # with one line less the name is read whole
    shorter = [line for line in page if line != "Banks,"]
    assert one_table(shorter).rows[1].category == (
        "Bodies Corporate (includes Government Companies, Clearing Members, "
        "Financial Institutions and Trusts)"
    )
