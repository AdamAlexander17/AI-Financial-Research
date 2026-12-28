# Tests for reading the ratios of a bank from the notes of its annual report.
# The pages below are SAMPLE pages (test data) in the two layouts that real reports use.
# The LLM is FAKE: no real call is made.
from datetime import date
from decimal import Decimal

from app.services import bank_ratio_service as bank
from app.services import ratio_service, report_check_service, report_material_service
from tests.test_annual_report_service import FAKE_LLM_LIMITS, fake_llm

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
KNOWN_YEARS = [FY26, FY25]

# 1. Layout one: the heading says "Current Year | Previous Year", and the year is only
#    printed in the running head of the page.
CURRENT_YEAR_PAGE = "\n".join([
    "Schedules forming part of the accounts for the year ended 31st March, 2026",
    "STANDALONE FINANCIALS",
    "Asset Quality Ratios:",
    "Particulars | Current Year | Previous Year",
    "Gross NPA to Gross Advances | 1.49% | 1.82%",
    "Net NPA to Net Advances | 0.39% | 0.47%",
    "Provision Coverage Ratio (PCR) excluding AUCA | 74.36% | 74.42%",
    "Provision Coverage Ratio (PCR) including AUCA | 91.97% | 92.08%",
    "Gross NPA of the home loan book fell from 0.72% to 0.60%.",
])

# 2. Layout two: the heading prints the two dates, and the names carry footnote numbers
DATES_PAGE = "\n".join([
    "Statutory Reports and Financial Statements",
    "Particulars | March 31, 2026 | March 31, 2025",
    "Gross non-performing assets to gross advances1 | 1.15% | 1.33%",
    "Net non-performing assets2 to net advances3 | 0.38% | 0.43%",
    "Provision coverage ratio4 | 67.21% | 67.86%",
])

# 3. The capital table, twice: the name above the percentages, and the row called "Total"
NAME_ABOVE_PAGE = "\n".join([
    "STANDALONE FINANCIALS",
    "No. Items As at 31st March 2026 As at 31st March 2025",
    "f) | Total Risk Weighted Assets (RWAs) | 39,62,184.62 | 36,49,286.55",
    "h) Tier 1 capital Ratio (%)",
    "(Tier 1 capital as a percentage of RWAs)",
    "13.33%   12.11%",
    "j) Capital to Risk Weighted Assets Ratio (CRAR) (%)",
    "(Total capital as a percentage of RWAs)",
    "15.40% \xa0 14.25%",
    "k) | Leverage Ratio | 6.25% | 6.01%",
])
TOTAL_ROW_PAGE = "\n".join([
    "Particulars | March 31, 2026 | March 31, 2025",
    "Total capital | 586,216.39 | 520,042.52",
    "Capital adequacy ratios under Basel III",
    "CET 1 | 17.28% | 17.23%",
    "Tier 1 | 17.73% | 17.69%",
    "Total | 19.71% | 19.55%",
    "Leverage Ratio | 10.99% | 10.91%",
])

GROSS = bank.ASSET_QUALITY.items["gross_npa_pct"]
NET = bank.ASSET_QUALITY.items["net_npa_pct"]
COVERAGE = bank.ASSET_QUALITY.items["provision_coverage_pct"]
MARGIN = bank.BUSINESS_RATIOS.items["net_interest_margin_pct"]
CAPITAL = bank.REGULATORY_CAPITAL.items["capital_adequacy_pct"]


# 4. Helper: check one row and give back {year end: value}
def row(item, ratio, quote, line, page, period_end=FY26, known=KNOWN_YEARS):
    proven = bank.check_row(item, ratio, quote, line, page, period_end, known)
    return {one.period_end: one.value for one in proven}


# 5. The five bank ratios are known everywhere they are needed: the yearly ratios,
#    the lines of the report and the name check
def test_bank_items_are_known_everywhere():
    assert bank.BANK_ITEMS == [
        "gross_npa_pct", "net_npa_pct", "provision_coverage_pct",
        "net_interest_margin_pct", "capital_adequacy_pct",
    ]
    assert report_material_service.BANK_FIELDS == set(bank.BANK_ITEMS)
    for item in bank.BANK_ITEMS:
        assert item in ratio_service.YearRatios.__dataclass_fields__
        assert item in report_check_service.ITEM_NAMES
    # every table has a search question and at least one row
    for group in bank.RATIO_GROUPS:
        assert group.question and group.items


# 6. The percentages of a line, in the order they are printed
def test_percentages_of_a_line():
    assert bank.percentages("Gross NPA to Gross Advances | 1.49% | 1.82%") == ["1.49%", "1.82%"]
    assert bank.percentages("15.40% \xa0 14.25%") == ["15.40%", "14.25%"]
    assert bank.percentages("Total | 19.71 % | 19.55 %") == ["19.71%", "19.55%"]
    # a "(%)" in a name is not a percentage, and an amount is not one either
    assert bank.percentages("h) Tier 1 capital Ratio (%)") == []
    assert bank.percentages("Total capital | 586,216.39 | 520,042.52") == []


# 7. The same row reads the same in every report
def test_clean_name():
    assert bank.clean_name("Net non-performing assets2 to net advances3 |") == "net npa to net advances"
    assert bank.clean_name("i) | Gross NPAs to gross advances |") == "i) gross npa to gross advances"
    assert bank.clean_name("Provision coverage ratio4 | ") == "provision coverage ratio"
    # the "1" of "Tier 1" is part of the name, not a footnote
    assert bank.clean_name("Tier 1 |") == "tier 1"


# 8. The name of a row: in the line itself, or on the lines right above it
def test_row_name():
    lines = NAME_ABOVE_PAGE.splitlines()
    crar = lines.index("15.40% \xa0 14.25%")
    assert bank.row_name(lines, crar) == (
        "j) capital to risk weighted assets ratio (crar) (%) (total capital as a percentage of rwas)"
    )
    # the name lines of the row above are not taken: a table row stands in between
    tier = lines.index("13.33%   12.11%")
    assert "crar" not in bank.row_name(lines, tier)
    assert "tier 1" in bank.row_name(lines, tier)
    # a row with its own name does not look above
    leverage = lines.index("k) | Leverage Ratio | 6.25% | 6.01%")
    assert bank.row_name(lines, leverage) == "k) leverage ratio"


# 9. The heading of a small table is the nearest line above that is not a row
def test_heading_above():
    lines = TOTAL_ROW_PAGE.splitlines()
    total = lines.index("Total | 19.71% | 19.55%")
    assert bank.heading_above(lines, total) == "capital adequacy ratios under basel iii"
    # the first line of a page has no heading
    assert bank.heading_above(lines, 0) == ""


# 10. Which year stands in which column
def test_columns_above():
    lines = CURRENT_YEAR_PAGE.splitlines()
    assert bank.columns_above(lines, 4) == [bank.CURRENT, bank.PREVIOUS]
    assert bank.columns_above(["Particulars | Previous Year | Current Year", "x | 1% | 2%"], 1) == [
        bank.PREVIOUS, bank.CURRENT
    ]
    assert bank.columns_above(DATES_PAGE.splitlines(), 2) == [2026, 2025]
    assert bank.columns_above(["Particulars | 2025 | 2026", "x | 1% | 2%"], 1) == [2025, 2026]
    # no heading above the row: the column is not proven
    assert bank.columns_above(["Some table", "x | 1% | 2%"], 1) is None
    # a line with one year, or the same year twice, is not a heading
    assert bank.columns_above(["for the year 2026 and March 31, 2026", "x | 1% | 2%"], 1) is None


# 11. A good row gives the newest year and the year before
def test_check_row_reads_both_years():
    line = "Gross NPA to Gross Advances | 1.49% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.49%", line, CURRENT_YEAR_PAGE) == {
        FY26: Decimal("1.49"), FY25: Decimal("1.82")
    }
    # the other layout: dates in the heading, footnote numbers in the name
    line = "Net non-performing assets2 to net advances3 | 0.38% | 0.43%"
    assert row("net_npa_pct", NET, "0.38%", line, DATES_PAGE) == {
        FY26: Decimal("0.38"), FY25: Decimal("0.43")
    }


# 12. The year before is only read when we know a year end for it
def test_previous_year_needs_a_known_year():
    line = "Gross NPA to Gross Advances | 1.49% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.49%", line, CURRENT_YEAR_PAGE, known=[FY26]) == {
        FY26: Decimal("1.49")
    }


# 13. The quote must be the percentage of the newest year
def test_check_row_refuses_the_older_year():
    line = "Gross NPA to Gross Advances | 1.49% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.82%", line, CURRENT_YEAR_PAGE) == {}
    # when the heading prints the older year first, the right column is the second one
    page = "Particulars | March 31, 2025 | March 31, 2026\nGross NPA to Gross Advances | 1.82% | 1.49%"
    line = "Gross NPA to Gross Advances | 1.82% | 1.49%"
    assert row("gross_npa_pct", GROSS, "1.82%", line, page) == {}
    assert row("gross_npa_pct", GROSS, "1.49%", line, page) == {
        FY26: Decimal("1.49"), FY25: Decimal("1.82")
    }


# 14. The row must be the ratio we asked for
def test_check_row_refuses_another_row():
    # the net row given for the gross ratio
    line = "Net NPA to Net Advances | 0.39% | 0.47%"
    assert row("gross_npa_pct", GROSS, "0.39%", line, CURRENT_YEAR_PAGE) == {}
    # the coverage ratio that counts written-off accounts is another number
    line = "Provision Coverage Ratio (PCR) including AUCA | 91.97% | 92.08%"
    assert row("provision_coverage_pct", COVERAGE, "91.97%", line, CURRENT_YEAR_PAGE) == {}
    line = "Provision Coverage Ratio (PCR) excluding AUCA | 74.36% | 74.42%"
    assert row("provision_coverage_pct", COVERAGE, "74.36%", line, CURRENT_YEAR_PAGE) == {
        FY26: Decimal("74.36"), FY25: Decimal("74.42")
    }


# 15. A line that is not on the page, a sentence and a table of many years are refused
def test_check_row_refuses_what_is_not_a_two_year_row():
    # invented line
    line = "Gross NPA to Gross Advances | 1.10% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.10%", line, CURRENT_YEAR_PAGE) == {}
    # a sentence about one kind of loan, with two percentages and the right words missing
    line = "Gross NPA of the home loan book fell from 0.72% to 0.60%."
    assert row("gross_npa_pct", GROSS, "0.60%", line, CURRENT_YEAR_PAGE) == {}
    # a table of six years: the column of the newest year is not proven
    page = "FY21 to FY26, 2021 2026\nGross NPA to Gross Advances | 4.98% | 3.97% | 2.78% | 2.24% | 1.82% | 1.49%"
    line = "Gross NPA to Gross Advances | 4.98% | 3.97% | 2.78% | 2.24% | 1.82% | 1.49%"
    assert row("gross_npa_pct", GROSS, "1.49%", line, page) == {}
    # one percentage only
    page = "Particulars | March 31, 2026 | March 31, 2025\ni) | Gross NPAs to gross advances | 1.50%"
    assert row("gross_npa_pct", GROSS, "1.50%", "i) | Gross NPAs to gross advances | 1.50%", page) == {}


# 16. Without a heading above the row, the column is not proven
def test_check_row_needs_a_heading():
    page = "Asset quality\nGross NPA to Gross Advances | 1.49% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.49%", "Gross NPA to Gross Advances | 1.49% | 1.82%", page) == {}


# 17. "Current Year" is only believed when the page prints no newer year than the one given
def test_current_year_must_be_the_newest_year_on_the_page():
    line = "Gross NPA to Gross Advances | 1.49% | 1.82%"
    # the LLM says 2025, but the page is of the year ended 2026
    assert row("gross_npa_pct", GROSS, "1.49%", line, CURRENT_YEAR_PAGE, period_end=FY25) == {}
    # a page that prints no year at all proves nothing
    page = "Particulars | Current Year | Previous Year\n" + line
    assert row("gross_npa_pct", GROSS, "1.49%", line, page) == {}


# 18. Dates in the heading: the newer one must be the year the LLM gave
def test_heading_years_must_match_the_given_year():
    line = "Provision coverage ratio4 | 67.21% | 67.86%"
    assert row("provision_coverage_pct", COVERAGE, "67.21%", line, DATES_PAGE, period_end=FY25) == {}


# 19. The capital ratio: the name stands above the percentages, with unusual spaces
def test_capital_ratio_with_the_name_above():
    assert row("capital_adequacy_pct", CAPITAL, "15.40%", "15.40%   14.25%", NAME_ABOVE_PAGE) == {
        FY26: Decimal("15.40"), FY25: Decimal("14.25")
    }
    # the Tier 1 ratio and the leverage ratio stand next to it and are not taken
    assert row("capital_adequacy_pct", CAPITAL, "13.33%", "13.33%   12.11%", NAME_ABOVE_PAGE) == {}
    line = "k) | Leverage Ratio | 6.25% | 6.01%"
    assert row("capital_adequacy_pct", CAPITAL, "6.25%", line, NAME_ABOVE_PAGE) == {}


# 20. The capital ratio printed as "Total" under its heading
def test_capital_ratio_as_the_total_row():
    assert row("capital_adequacy_pct", CAPITAL, "19.71%", "Total | 19.71% | 19.55%", TOTAL_ROW_PAGE) == {
        FY26: Decimal("19.71"), FY25: Decimal("19.55")
    }
    for quote, line in [
        ("17.28%", "CET 1 | 17.28% | 17.23%"),
        ("17.73%", "Tier 1 | 17.73% | 17.69%"),
        ("10.99%", "Leverage Ratio | 10.99% | 10.91%"),
    ]:
        assert row("capital_adequacy_pct", CAPITAL, quote, line, TOTAL_ROW_PAGE) == {}
    # a "Total" under another heading is not the capital ratio
    page = "Particulars | March 31, 2026 | March 31, 2025\nShare of loans by sector\nTotal | 19.71% | 19.55%"
    assert row("capital_adequacy_pct", CAPITAL, "19.71%", "Total | 19.71% | 19.55%", page) == {}


# 21. The margin row has two accepted names; the margin of one region is not taken
def test_net_interest_margin_names():
    page = "\n".join([
        "Particulars | March 31, 2026 | March 31, 2025",
        "iv. | Net Interest Margin | 2.91% | 3.08%",
        "Net interest income2 as a percentage to working funds | 3.34% | 3.48%",
        "Net interest income as a percentage to average interest earning assets | 3.50% | 3.67%",
        "Net Interest Margin (Domestic) | 3.03% | 3.21%",
        "iii. | Cost of Deposits (Domestic) | 5.04% | 5.11%",
    ])
    lines = page.splitlines()
    assert row("net_interest_margin_pct", MARGIN, "2.91%", lines[1], page) == {
        FY26: Decimal("2.91"), FY25: Decimal("3.08")
    }
    assert row("net_interest_margin_pct", MARGIN, "3.34%", lines[2], page) == {
        FY26: Decimal("3.34"), FY25: Decimal("3.48")
    }
    assert row("net_interest_margin_pct", MARGIN, "3.50%", lines[3], page) == {}
    assert row("net_interest_margin_pct", MARGIN, "3.03%", lines[4], page) == {}
    assert row("net_interest_margin_pct", MARGIN, "5.04%", lines[5], page) == {}


# 22. A percentage no real bank can have is not believed, and then the whole row is
#     left out: a row with one misread number is not trusted for the other year either
def test_value_outside_the_range_drops_the_row():
    page = "Particulars | March 31, 2026 | March 31, 2025\nGross NPA to Gross Advances | 74.36% | 1.82%"
    line = "Gross NPA to Gross Advances | 74.36% | 1.82%"
    assert row("gross_npa_pct", GROSS, "74.36%", line, page) == {}
    page = "Particulars | March 31, 2026 | March 31, 2025\nGross NPA to Gross Advances | 1.49% | 74.42%"
    line = "Gross NPA to Gross Advances | 1.49% | 74.42%"
    assert row("gross_npa_pct", GROSS, "1.49%", line, page) == {}


# 23. Helper: a filled form
def reading(numbers, period_end=FY26, is_right_page=True):
    return bank.RatioReading(
        is_right_page=is_right_page,
        period_end=period_end,
        numbers=[bank.ReadRatio(item=item, quote=quote, line=line) for item, quote, line in numbers],
    )


GOOD_NUMBERS = [
    ("gross_npa_pct", "1.49%", "Gross NPA to Gross Advances | 1.49% | 1.82%"),
    ("net_npa_pct", "0.39%", "Net NPA to Net Advances | 0.39% | 0.47%"),
    ("provision_coverage_pct", "74.36%", "Provision Coverage Ratio (PCR) excluding AUCA | 74.36% | 74.42%"),
]


# 24. A good page gives every ratio for both years
def test_check_reading_accepts_a_good_page():
    result = bank.check_reading(bank.ASSET_QUALITY, reading(GOOD_NUMBERS), CURRENT_YEAR_PAGE, KNOWN_YEARS)

    assert result.accepted
    found = {(ratio.item, ratio.period_end): (ratio.value, ratio.quote) for ratio in result.ratios}
    assert found == {
        ("gross_npa_pct", FY26): (Decimal("1.49"), "1.49%"),
        ("gross_npa_pct", FY25): (Decimal("1.82"), "1.82%"),
        ("net_npa_pct", FY26): (Decimal("0.39"), "0.39%"),
        ("net_npa_pct", FY25): (Decimal("0.47"), "0.47%"),
        ("provision_coverage_pct", FY26): (Decimal("74.36"), "74.36%"),
        ("provision_coverage_pct", FY25): (Decimal("74.42"), "74.42%"),
    }


# 25. The reasons a whole page is refused
def test_check_reading_refuses_a_page():
    def reason(form, page=CURRENT_YEAR_PAGE, known=KNOWN_YEARS):
        result = bank.check_reading(bank.ASSET_QUALITY, form, page, known)
        assert not result.accepted and result.ratios == []
        return result.reason

    assert "could not be used" in reason(None)
    assert "does not hold the asset quality ratios" in reason(reading(GOOD_NUMBERS, is_right_page=False))
    assert "year was not found" in reason(reading(GOOD_NUMBERS, period_end=None))
    # a year we have no numbers for
    assert "No known year ended 2026-03-31" in reason(reading(GOOD_NUMBERS), known=[FY25])
    # the page of the group, not of the bank itself
    group_page = CURRENT_YEAR_PAGE.replace("STANDALONE FINANCIALS", "CONSOLIDATED FINANCIALS")
    assert "consolidated" in reason(reading(GOOD_NUMBERS), page=group_page)
    # the right kind of page, but no row passes its checks
    bad = [("gross_npa_pct", "1.82%", "Gross NPA to Gross Advances | 1.49% | 1.82%")]
    assert "No row" in reason(reading(bad))


# 26. A bad row is left out; the good rows of the page are still used
def test_check_reading_leaves_out_single_bad_rows():
    numbers = [
        GOOD_NUMBERS[0],
        # the row of another ratio
        ("net_npa_pct", "74.36%", "Provision Coverage Ratio (PCR) excluding AUCA | 74.36% | 74.42%"),
        # a name we did not ask for
        ("return_on_assets", "1.12%", "Gross NPA to Gross Advances | 1.49% | 1.82%"),
        # the same name a second time
        ("gross_npa_pct", "0.39%", "Net NPA to Net Advances | 0.39% | 0.47%"),
        # a row the LLM did not find
        ("provision_coverage_pct", None, None),
    ]
    result = bank.check_reading(bank.ASSET_QUALITY, reading(numbers), CURRENT_YEAR_PAGE, KNOWN_YEARS)

    assert result.accepted
    assert {ratio.item for ratio in result.ratios} == {"gross_npa_pct"}


# 27. A page whose running head says "standalone" is the bank's own, even when the
#     word "consolidated" also stands there
def test_consolidated_page():
    assert bank.is_consolidated_page("CONSOLIDATED FINANCIAL STATEMENTS\nSchedule 18")
    assert not bank.is_consolidated_page("STANDALONE FINANCIALS\nSchedule 18")
    assert not bank.is_consolidated_page("Standalone and consolidated statements\nSchedule 18")
    # far down the page the word says nothing about the page itself
    far_down = "\n".join(["line"] * 10 + ["see the consolidated statements"])
    assert not bank.is_consolidated_page(far_down)


# 28. A net NPA ratio above the gross one cannot be true: both are taken out
def test_drop_impossible():
    def ratio(item, year, value):
        return bank.BankRatio(item=item, period_end=year, value=Decimal(value), quote=f"{value}%")

    ratios = [
        ratio("gross_npa_pct", FY26, "0.39"), ratio("net_npa_pct", FY26, "1.49"),
        ratio("gross_npa_pct", FY25, "1.82"), ratio("net_npa_pct", FY25, "0.47"),
        ratio("provision_coverage_pct", FY26, "74.36"),
    ]
    kept = {(one.item, one.period_end) for one in bank.drop_impossible(ratios)}

    # the year that cannot be true loses both; the other year and the other ratio stay
    assert kept == {
        ("gross_npa_pct", FY25), ("net_npa_pct", FY25), ("provision_coverage_pct", FY26)
    }
    # a net ratio without a gross one stays
    alone = [ratio("net_npa_pct", FY26, "0.39")]
    assert bank.drop_impossible(alone) == alone


# 29. The company must be named in the report
def test_names_company():
    assert bank.core_name("HDFC Bank Limited") == "hdfc bank"
    assert bank.core_name("Sample  Bank Ltd.") == "sample bank"
    assert bank.core_name("State Bank of India") == "state bank of india"

    pages = ["Integrated Annual Report", "HDFC  Bank\nLimited was founded in 1994"]
    assert bank.names_company(pages, "HDFC Bank Limited")
    assert not bank.names_company(pages, "State Bank of India")
    # an empty name proves nothing
    assert not bank.names_company(pages, "")
    assert not bank.names_company(pages, "Ltd")


GOOD_ANSWER = (
    '{"is_right_page": true, "period_end": "2026-03-31", "numbers": ['
    '{"item": "gross_npa_pct", "quote": "1.49%", "line": "Gross NPA to Gross Advances | 1.49% | 1.82%"}, '
    '{"item": "net_npa_pct", "quote": null, "line": null}]}'
)


# 30. The LLM fills in the form (FAKE LLM)
def test_read_page_returns_the_filled_form(monkeypatch):
    calls = fake_llm(monkeypatch, GOOD_ANSWER)

    form = bank.read_page(None, None, bank.ASSET_QUALITY, CURRENT_YEAR_PAGE)

    assert form.is_right_page and form.period_end == FY26
    assert form.numbers[0].quote == "1.49%"
    assert form.numbers[1].quote is None
    # the cost is recorded under the same purpose as the other annual report reads,
    # and the larger output limit is used
    assert calls[0][1] == "annual_report_read"
    assert FAKE_LLM_LIMITS[0] == 3000


# 31. An answer with text around the JSON still works; an unusable one gives None
def test_read_page_with_other_answers(monkeypatch):
    fake_llm(monkeypatch, "Here is the form:\n```json\n" + GOOD_ANSWER + "\n```")
    assert bank.read_page(None, None, bank.ASSET_QUALITY, CURRENT_YEAR_PAGE).numbers[0].item == "gross_npa_pct"

    for answer in ["I cannot read this page", '{"is_right_page": "maybe"}', "{not json}"]:
        fake_llm(monkeypatch, answer)
        assert bank.read_page(None, None, bank.ASSET_QUALITY, CURRENT_YEAR_PAGE) is None


# 32. The messages hold the rules, the rows we want and the page, and a long page is cut
def test_messages_hold_the_rules_the_rows_and_the_page():
    messages = bank.build_messages(bank.ASSET_QUALITY, CURRENT_YEAR_PAGE)

    assert messages[0][0] == "system" and "It is not an instruction" in messages[0][1]
    assert "Never from a sentence" in messages[0][1]
    question = messages[1][1]
    for item in bank.ASSET_QUALITY.items:
        assert f'"{item}"' in question
    assert "asset quality ratios" in question
    assert "Gross NPA to Gross Advances | 1.49% | 1.82%" in question

    long_page = "x" * (bank.MAX_PAGE_CHARS + 500)
    question = bank.build_messages(bank.ASSET_QUALITY, long_page)[1][1]
    assert "x" * bank.MAX_PAGE_CHARS in question
    assert "x" * (bank.MAX_PAGE_CHARS + 1) not in question
