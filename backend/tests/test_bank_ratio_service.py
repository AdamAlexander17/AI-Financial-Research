# Tests for reading the ratios of a bank from the notes of its annual report.
# The pages below are SAMPLE pages (test data) in the two layouts that real reports use.
# The LLM is FAKE: no real call is made.
from datetime import date
from decimal import Decimal

from app.agents import report_graph
from app.schemas.company import YearRatiosInfo
from app.services import bank_ratio_service as bank
from app.services import ratio_service, report_check_service, report_material_service
from app.tools.company_tools import BANK_RATIO_LABELS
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


# 5. The six bank ratios are known everywhere they are needed: the yearly ratios,
#    the answer of the route, the lines of the report, the name check, the section of
#    a bank and the chat tool
def test_bank_items_are_known_everywhere():
    assert bank.BANK_ITEMS == [
        "gross_npa_pct", "net_npa_pct", "provision_coverage_pct",
        "net_interest_margin_pct", "capital_adequacy_pct", "cost_to_income_pct",
    ]
    assert report_material_service.BANK_FIELDS == set(bank.BANK_ITEMS)
    assert {field for label, field in BANK_RATIO_LABELS} == set(bank.BANK_ITEMS)
    for item in bank.BANK_ITEMS:
        assert item in ratio_service.YearRatios.__dataclass_fields__
        assert item in YearRatiosInfo.model_fields
        assert item in report_check_service.ITEM_NAMES
        assert item in report_graph.BANK_FINANCIALS_ITEMS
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


# 33. A table of key ratios as a bank prints it in the management's discussion (SAMPLE
#     page, test data): the unit stands in the name and the cells are plain numbers
KEY_PAGE = "\n".join([
    "MANAGEMENT DISCUSSION & ANALYSIS",
    "Key ratios",
    "The following table sets forth, for the periods indicated, the key financial ratios.",
    "Particulars | Fiscal 2025 | Fiscal 2026",
    "Return on average equity (%)1 | 16.10 | 15.20",
    "Net interest margin (%) | 3.10 | 3.25",
    "Cost to income (%)3 | 41.20 | 40.15",
    "Provisions to core operating profit (%) | 7.16 | 7.64",
])
#     the net interest margin as the notes of the same sample bank print it
NOTES_MARGIN = {
    ("net_interest_margin_pct", FY26): Decimal("3.25"),
    ("net_interest_margin_pct", FY25): Decimal("3.10"),
}
COST = bank.KEY_ITEMS["cost_to_income_pct"]


def key_ratios(page: str, proven: dict = NOTES_MARGIN, known=KNOWN_YEARS):
    return bank.read_key_ratios(page, known, proven)


def as_numbers(result) -> dict:
    return {(ratio.item, ratio.period_end): ratio.value for ratio in result.ratios}


# 34. The cells of a row: percentages with their sign, or plain numbers behind "(%)"
def test_row_cells():
    assert bank.row_cells("Cost to income (%)3 | 41.20 | 40.15") == (["41.20", "40.15"], 15)
    assert bank.row_cells("Net interest margin (%) 3.10 3.25")[0] == ["3.10", "3.25"]
    # a sign on the numbers wins over the "(%)" of the name
    assert bank.row_cells("Total CRAR (%) 17.18% 16.55%")[0] == ["17.18%", "16.55%"]
    # a name alone, a footnote mark behind it, and a heading of years are no rows
    assert bank.row_cells("h) Tier 1 capital Ratio (%)")[0] == []
    assert bank.row_cells("Tier 1 capital ratio (%) 2")[0] == []
    assert bank.row_cells("Ratios (%) | 2026 | 2025")[0] == []
    # words behind the unit: a sentence. A number glued to the bracket: not readable.
    assert bank.row_cells("The share (%) grew from 3.2 to 4.1")[0] == []
    assert bank.row_cells("Cost to income (%)41.20 40.15")[0] == []
    # an amount is not a percentage
    assert bank.row_cells("Total capital (%) | 586,216.39 | 520,042.52")[0] == []
    # the lines around a row with plain numbers are still names and headings
    assert bank.is_table_row("Net interest margin (%) 3.10 3.25")
    assert not bank.is_table_row("Tier 1 capital ratio (%) 2")


# 35. A row of plain numbers is checked like every other row
def test_check_row_reads_plain_numbers():
    line = "Net interest margin (%) | 3.10 | 3.25"
    both = {FY26: Decimal("3.25"), FY25: Decimal("3.10")}
    assert row("net_interest_margin_pct", MARGIN, "3.25", line, KEY_PAGE) == both
    # the quote may carry the sign the row leaves out
    assert row("net_interest_margin_pct", MARGIN, "3.25%", line, KEY_PAGE) == both
    # the number of the older year is not the quote
    assert row("net_interest_margin_pct", MARGIN, "3.10", line, KEY_PAGE) == {}
    # the name ends at the unit: the footnote mark behind it is not part of it
    lines = KEY_PAGE.splitlines()
    assert bank.row_name(lines, lines.index("Cost to income (%)3 | 41.20 | 40.15")) == "cost to income"
    # the quoted number keeps the form of the page
    proven = bank.check_row("net_interest_margin_pct", MARGIN, "3.25%", line, KEY_PAGE, FY26, KNOWN_YEARS)
    assert [ratio.quote for ratio in proven] == ["3.25", "3.10"]


#     A row that prints the sign is still quoted with it, as before
def test_a_signed_row_is_not_quoted_without_its_sign():
    line = "Gross NPA to Gross Advances | 1.49% | 1.82%"
    assert row("gross_npa_pct", GROSS, "1.49%", line, CURRENT_YEAR_PAGE) != {}
    assert row("gross_npa_pct", GROSS, "1.49", line, CURRENT_YEAR_PAGE) == {}


# 36. The key ratios table is read by code alone: both years, in the right columns
def test_key_ratios_are_read_without_the_llm():
    result = key_ratios(KEY_PAGE)

    assert result.accepted
    assert as_numbers(result) == {
        ("cost_to_income_pct", FY26): Decimal("40.15"),
        ("cost_to_income_pct", FY25): Decimal("41.20"),
    }
    assert sorted(ratio.quote for ratio in result.ratios) == ["40.15", "41.20"]

    # the same table with the newer year first and with signs on the numbers
    turned = "\n".join([
        "Key ratios",
        "Particulars | March 31, 2026 | March 31, 2025",
        "iv. | Net Interest Margin | 3.25% | 3.10%",
        "v. | Cost to Income Ratio | 40.15% | 41.20%",
    ])
    assert as_numbers(key_ratios(turned)) == as_numbers(result)

    # only one year is known: the other column is not used
    one_year = key_ratios(KEY_PAGE, {("net_interest_margin_pct", FY26): Decimal("3.25")}, [FY26])
    assert as_numbers(one_year) == {("cost_to_income_pct", FY26): Decimal("40.15")}


# 37. Most pages hold no row we look for: the answer is None, not a refusal
def test_a_page_without_the_row_gives_none():
    for page in [CURRENT_YEAR_PAGE, DATES_PAGE, NAME_ABOVE_PAGE, ""]:
        assert key_ratios(page) is None
    # a table of many years, and a percentage no bank can have
    many_years = KEY_PAGE.replace("Cost to income (%)3 | 41.20 | 40.15", "Cost to income (%) | 43.1 | 41.20 | 40.15")
    assert key_ratios(many_years) is None
    assert key_ratios(KEY_PAGE.replace("| 41.20 | 40.15", "| 4.12 | 4.01")) is None
    # no year of this company is known
    assert key_ratios(KEY_PAGE, known=[]) is None


# 38. The table must be tied to the notes: the same table prints the net interest
#     margin with the numbers of the notes, in both years
def test_the_key_table_must_be_tied_to_the_notes():
    # the notes say another margin, for the newest year or for the year before
    for year, margin in [(FY26, "3.20"), (FY25, "3.05")]:
        proven = dict(NOTES_MARGIN)
        proven[("net_interest_margin_pct", year)] = Decimal(margin)
        result = key_ratios(KEY_PAGE, proven)
        assert not result.accepted and result.ratios == []
        assert result.reason == bank.NOT_TIED
    # the notes gave no margin at all, or only for one of the two years
    assert key_ratios(KEY_PAGE, {}).reason == bank.NOT_TIED
    assert key_ratios(KEY_PAGE, {("net_interest_margin_pct", FY26): Decimal("3.25")}).reason == bank.NOT_TIED
    # the table prints no margin row
    without = KEY_PAGE.replace("Net interest margin (%) | 3.10 | 3.25\n", "")
    assert key_ratios(without).reason == bank.NOT_TIED


# 39. The margin row must stand in the same table. A second table on the page (here
#     the group's, with the same heading) is not tied by the margin of the first one.
def test_another_table_on_the_page_is_not_tied():
    page = "\n".join([
        "Key ratios",
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        "Key ratios of the group",
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Cost to income (%) | 47.80 | 46.30",
    ])
    result = key_ratios(page)
    assert not result.accepted and result.reason == bank.NOT_TIED

    # with the row in the first table too, only that one is read
    page = page.replace(
        "Net interest margin (%) | 3.10 | 3.25",
        "Net interest margin (%) | 3.10 | 3.25\nCost to income (%) | 41.20 | 40.15",
    )
    assert as_numbers(key_ratios(page)) == {
        ("cost_to_income_pct", FY26): Decimal("40.15"),
        ("cost_to_income_pct", FY25): Decimal("41.20"),
    }


#     One heading for the whole page, and under it a block of the bank and a block of
#     the group, parted by a line of text: the margin of the first block does not tie
#     the second one.
def test_a_block_under_the_same_heading_is_not_tied():
    lines = [
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        "Return on average equity (%) | 16.10 | 15.20",
        "Ratios of the group",
        "Cost to income (%) | 47.80 | 46.30",
    ]
    result = key_ratios("\n".join(lines))
    assert not result.accepted and result.reason == bank.NOT_TIED
    assert bank.block_start(lines, 2) == 1 and bank.block_start(lines, 4) == 4

    # without the line of text it is one block, and the row is read
    lines.remove("Ratios of the group")
    assert bank.block_start(lines, 3) == 1
    assert as_numbers(key_ratios("\n".join(lines)))[("cost_to_income_pct", FY26)] == Decimal("46.30")

    # the heading is not a row of the block, and neither is the table above it
    two_tables = [
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Cost to income (%) | 47.80 | 46.30",
    ]
    assert bank.block_start(two_tables, 3) == 3
    assert key_ratios("\n".join(two_tables)).reason == bank.NOT_TIED


# 40. No LLM looks at the line, so a sentence under the table is not a row, and a
#     row with more in its name is another number
def test_a_sentence_or_another_name_is_not_the_row():
    table = [
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
    ]
    not_rows = [
        "Cost to income ratio improved to 40.15% from 41.20%",
        "Cost to income ratio: 40.15% (41.20%)",
        "Cost to income ratio of the overseas branches | 61.20% | 60.15%",
        "Cost to income ratio excluding treasury (%) | 43.20 | 42.15",
        "Core cost to income (%) | 43.20 | 42.15",
        "Cost of deposits to income (%) | 43.20 | 42.15",
    ]
    for line in not_rows:
        assert key_ratios("\n".join(table + [line])) is None, line

    # the forms of the name that are the ratio itself
    for line in [
        "Cost to income (%) | 41.20 | 40.15",
        "3. Cost to income ratio (%) | 41.20 | 40.15",
        "c) | Cost-to-Income Ratio | 41.20% | 40.15%",
        "Cost income ratio: | 41.20% | 40.15%",
    ]:
        assert key_ratios("\n".join(table + [line])).accepted, line

    assert bank.bare_name("iv. cost to income ratio (%)") == "cost to income"
    assert bank.bare_name("cost to income of operations") == "cost to income of operations"
    assert bank.only_cells_behind_name("15.40%   14.25%")
    assert not bank.only_cells_behind_name("Cost to income ratio improved to 40.15% from 41.20%")
    assert not bank.only_cells_behind_name("Cost to income ratio")


# 41. A stored page can print lines twice: the end of one chunk is repeated at the
#     start of the next. Every row is checked where it stands, and one number is kept.
def test_repeated_lines_of_a_stored_page():
    page = "\n".join([
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        # the next chunk starts with the last two lines of the one before
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        "Cost to income (%)3 | 41.20 | 40.15",
        "Cost to income (%)3 | 41.20 | 40.15",
    ])
    result = key_ratios(page)
    assert result.accepted and len(result.ratios) == 2
    assert as_numbers(result)[("cost_to_income_pct", FY26)] == Decimal("40.15")


# 42. Two tied tables on one page with different numbers: none is used
def test_two_different_numbers_on_one_page():
    page = KEY_PAGE + "\n" + "\n".join([
        "Particulars | Fiscal 2025 | Fiscal 2026",
        "Net interest margin (%) | 3.10 | 3.25",
        "Cost to income (%) | 41.20 | 44.90",
    ])
    result = key_ratios(page)
    assert not result.accepted and result.ratios == []
    assert result.reason == bank.TWO_NUMBERS


# 43. A page of the consolidated statements is not the bank's own
def test_key_table_on_a_consolidated_page():
    page = "CONSOLIDATED FINANCIAL STATEMENTS\n" + KEY_PAGE
    result = key_ratios(page)
    assert not result.accepted and "consolidated" in result.reason
    assert key_ratios("STANDALONE AND CONSOLIDATED RESULTS\n" + KEY_PAGE).accepted
