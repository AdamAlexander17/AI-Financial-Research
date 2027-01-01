# Tests for the working capital days on their way through the app:
# the summary, the uploaded file with gaps filled from market data, the chat tool
# and the report. The calculation itself is tested in test_ratio_service.py.
# Sample files built in memory and FAKE market data only: no real file, no network,
# no LLM call.

# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.agents import report_graph
from app.integrations import market_data_client
from app.integrations.market_data_client import CompanyProfile, FinancialValue
from app.services import (
    company_service,
    financial_upload_service,
    report_check_service,
    report_material_service,
    report_service,
)
from app.services.report_check_service import Source
from app.services.report_material_service import FINANCIALS
from app.tools import company_tools
from tests.test_chat import login_as
from tests.test_screener_excel_service import make_excel, sample_rows
from tests.test_usage import create_test_user

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)

# the text the chat tool writes behind the number, so the LLM knows the formula
FORMULA = "(current assets minus current liabilities minus cash, in days of sales)"


# 2. The FAKE market numbers of one company (test data).
#    FY2026: (500 - 300 - 50) / 1000 x 365 = 54.75 days.
#    FY2025 has sales only, so it has no working capital days.
def market_values() -> list[FinancialValue]:
    return [
        FinancialValue("income", "revenue", FY26, Decimal("1000")),
        FinancialValue("income", "net_income", FY26, Decimal("100")),
        FinancialValue("balance", "current_assets", FY26, Decimal("500")),
        FinancialValue("balance", "current_liabilities", FY26, Decimal("300")),
        FinancialValue("balance", "cash", FY26, Decimal("50")),
        FinancialValue("income", "revenue", FY25, Decimal("800")),
        FinancialValue("income", "net_income", FY25, Decimal("80")),
    ]


#    The same numbers without some items
def market_values_without(*items: str) -> list[FinancialValue]:
    return [value for value in market_values() if value.item not in items]


#    The same numbers, and short-term investments in FY2026.
#    Sales are 1000, so 100 is 36.5 days of sales and 5 is 1.83 days (the limit is 3).
def market_values_with_investments(amount: str) -> list[FinancialValue]:
    investments = FinancialValue("balance", "short_term_investments", FY26, Decimal(amount))
    return market_values() + [investments]


#    The note of the summary for a year whose number was left out
LEFT_OUT_FY26 = (
    "Working capital days are not shown for the year ended 2026-03-31: the company then "
    "held short-term investments worth more than 3 days of sales. They are part of the "
    "current assets, and the market data does not say how much of them is used in the "
    "business, so the number would not be reliable."
)


#    The same numbers with one number changed
def market_values_with(item: str, period_end: date, new_value: str) -> list[FinancialValue]:
    values = []
    for value in market_values():
        if value.item == item and value.period_end == period_end:
            value = FinancialValue(value.statement, item, period_end, Decimal(new_value))
        values.append(value)
    return values


# 3. FAKE market data fixture (tests only): no real Yahoo call is made.
#    "setup" changes what it gives: the industry, the currency of the statements
#    and the yearly numbers.
@pytest.fixture
def market(monkeypatch):
    setup = {"industry": "Auto Parts", "statement_currency": "INR", "values": market_values()}

    def fake_profile(ticker):
        return CompanyProfile(
            ticker=ticker,
            name="Sample Company (test data)",
            exchange="TEST",
            currency="INR",
            sector=None,
            industry=setup["industry"],
            price=Decimal("50"),
            price_time=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
            shares_outstanding=20,
            week52_high=Decimal("60"),
            week52_low=Decimal("40"),
            source="Test data",
            fetched_at=datetime(2026, 12, 25, 6, 30, tzinfo=timezone.utc),
            financial_currency=setup["statement_currency"],
        )

    def fake_values(ticker):
        return list(setup["values"])

    monkeypatch.setattr(market_data_client, "get_company_profile", fake_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)
    return setup


# 4. A sample Screener file (test data) for the same company.
#    The file is in crore. Its sales are 800 and 1000 rupees, the same as the fake
#    market data, and its cash is 20 and 50 rupees. A Screener file has no current
#    assets and no current liabilities.
def sample_file() -> bytes:
    rows = sample_rows()
    for row in rows:
        # the first "Sales" row is the yearly one; the quarterly row has four numbers
        if row and row[0] == "Sales" and len(row) == 3:
            row[1], row[2] = 0.00008, 0.0001
        if row and row[0] == "Cash & Bank":
            row[1], row[2] = 0.000002, 0.000005
    return make_excel(rows)


def upload_file(db, user) -> None:
    financial_upload_service.upload_screener_excel(db, user, "SAMPLE", "sample.xlsx", sample_file())


#    Helper: the years of a summary by their end date
def years_of(summary: dict) -> dict:
    return {year.period_end: year for year in summary["years"]}


# ---------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------

# 5. The summary route gives the number for a year that has all four numbers,
#    and nothing (not zero) for a year that does not
def test_the_summary_gives_the_working_capital_days(client, market):
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    newest, year_before = body["years"]
    assert newest["period_end"] == "2026-03-31"
    assert newest["working_capital_days"] == "54.75"
    assert year_before["period_end"] == "2025-03-31"
    assert year_before["working_capital_days"] is None


# 6. One missing number is enough for "not available"
@pytest.mark.parametrize("missing", ["current_assets", "current_liabilities", "cash"])
def test_the_summary_gives_nothing_when_one_number_is_missing(db_session, market, missing):
    market["values"] = market_values_without(missing)

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert years_of(summary)[FY26].working_capital_days is None


# 7. A bank, lender or insurer: the number has no meaning and is not shown.
#    The note of the summary names it.
def test_a_bank_gets_no_working_capital_days(db_session, market):
    market["industry"] = "Banks - Regional"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert years_of(summary)[FY26].working_capital_days is None
    assert summary["financials"].notes == [company_service.LENDER_NOTE]
    assert "working capital days" in company_service.LENDER_NOTE


# ---------------------------------------------------------------------------
# Short-term investments: with a lot of them the number is left out
# ---------------------------------------------------------------------------

# 7a. The row of the market data is read under our own name
def test_the_market_data_row_of_short_term_investments_is_read():
    import pandas as pd

    table = pd.DataFrame(
        {pd.Timestamp("2026-03-31"): [500.0, 120.0]},
        index=["Current Assets", "Other Short Term Investments"],
    )

    values = market_data_client.read_statement(table, "balance", market_data_client.BALANCE_ITEMS)

    found = {value.item: value.value for value in values}
    assert found == {"current_assets": Decimal("500.0"), "short_term_investments": Decimal("120.0")}


# 7b. A company with large short-term investments gets no number, and a note says why
def test_large_short_term_investments_leave_the_number_out(client, market):
    market["values"] = market_values_with_investments("100")
    headers = login_as(client, "a@example.com")

    body = client.get("/companies/SAMPLE/summary", headers=headers).json()

    assert body["years"][0]["period_end"] == "2026-03-31"
    assert body["years"][0]["working_capital_days"] is None
    assert body["financials"]["notes"] == [LEFT_OUT_FY26]


# 7c. Small investments change nothing: the number is shown and there is no note
def test_small_short_term_investments_change_nothing(db_session, market):
    market["values"] = market_values_with_investments("5")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    # (500 - 300 - 50) / 1000 x 365: the investments are not taken off
    assert years_of(summary)[FY26].working_capital_days == Decimal("54.75")
    assert summary["financials"].notes == []


# 7d. Two years left out: one note names both, the oldest first
def test_one_note_names_every_year_that_was_left_out(db_session, market):
    market["values"] = market_values_with_investments("100") + [
        FinancialValue("balance", "current_assets", FY25, Decimal("400")),
        FinancialValue("balance", "current_liabilities", FY25, Decimal("100")),
        FinancialValue("balance", "cash", FY25, Decimal("100")),
        FinancialValue("balance", "short_term_investments", FY25, Decimal("90")),
    ]

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert [year.working_capital_days for year in summary["years"]] == [None, None]
    notes = summary["financials"].notes
    assert len(notes) == 1
    assert notes[0].startswith(
        "Working capital days are not shown for the years ended 2025-03-31, 2026-03-31: "
    )


# 7e. A bank has its own note for all hidden ratios: no second note
def test_a_bank_with_investments_gets_only_the_note_of_a_bank(db_session, market):
    market["industry"] = "Banks - Regional"
    market["values"] = market_values_with_investments("100")

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert years_of(summary)[FY26].working_capital_days is None
    assert summary["financials"].notes == [company_service.LENDER_NOTE]


# 7f. The chat tool and the report: no number, the note, and no row in the table
def test_the_left_out_number_in_the_chat_tool_and_in_the_report(db_session, market):
    market["values"] = market_values_with_investments("100")
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    text = company_tools.format_summary(summary)
    labels = [row[0] for row in report_service.yearly_table(summary).rows]

    assert f"working capital days None {FORMULA}" in text
    assert f"Note: {LEFT_OUT_FY26}" in text
    assert "Working capital days" not in labels


# ---------------------------------------------------------------------------
# An uploaded file, with its gaps filled from the market data
# ---------------------------------------------------------------------------

# 8. The cash comes from the file, the current assets and current liabilities from
#    the market data. The summary says which items were filled in.
def test_the_file_gives_the_cash_and_the_market_data_fills_the_rest(db_session, market):
    # the market data has another cash number: it must NOT be used, the file wins
    market["values"] = market_values_with("cash", FY26, "170")
    user = create_test_user(db_session)
    upload_file(db_session, user)

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    years = years_of(summary)
    # (500 - 300 - 50) / 1000 x 365, with the 50 of the file and not the 170
    assert years[FY26].working_capital_days == Decimal("54.75")
    # the market data has no current assets for the year before
    assert years[FY25].working_capital_days is None
    assert summary["financials"].source == "Screener Excel (uploaded)"
    assert summary["financials"].filled_from_market == ["current_assets", "current_liabilities"]


# 8b. The same with large short-term investments in the market data: they are filled
#     in like the other gaps, and the number is left out with the note
def test_investments_of_the_market_data_count_for_a_file_too(db_session, market):
    market["values"] = market_values_with_investments("100")
    user = create_test_user(db_session)
    upload_file(db_session, user)

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    assert years_of(summary)[FY26].working_capital_days is None
    assert summary["financials"].filled_from_market == [
        "current_assets",
        "current_liabilities",
        "short_term_investments",
    ]
    assert summary["financials"].notes == [LEFT_OUT_FY26]


# 9. Sales of the file and of the market data do not agree: the two may be different
#    companies, so nothing is filled in and there is no number
def test_nothing_is_filled_in_when_the_sales_do_not_agree(db_session, market):
    market["values"] = market_values_with("revenue", FY26, "2000")
    user = create_test_user(db_session)
    upload_file(db_session, user)

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    assert years_of(summary)[FY26].working_capital_days is None
    assert summary["financials"].filled_from_market == []
    # the reader is told that the sales do not agree
    notes = summary["financials"].notes
    assert len(notes) == 1
    assert notes[0].startswith("Sales: the uploaded file differs from market data by more than 5%")


# 10. Market statements in another currency than the file (the real case: Infosys,
#     file in INR, market statements in USD): rupees of cash are never mixed with
#     dollars of current assets
def test_another_currency_is_never_mixed_in(db_session, market):
    market["statement_currency"] = "USD"
    user = create_test_user(db_session)
    upload_file(db_session, user)

    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    assert years_of(summary)[FY26].working_capital_days is None
    assert summary["financials"].filled_from_market == []
    assert summary["statement_currency"] == "INR"
    # the reader is told why nothing was filled in
    assert summary["financials"].notes[-1] == (
        "The market data statements of this company are in USD, not in INR, so nothing "
        "was filled in from them: every yearly number comes from the uploaded file."
    )


#     Without a file the market statements are used as they are: every number of the
#     formula is in the same currency, and days do not depend on the currency
def test_statements_in_another_currency_without_a_file(db_session, market):
    market["statement_currency"] = "USD"

    summary = company_service.get_company_summary(db_session, "SAMPLE")

    assert years_of(summary)[FY26].working_capital_days == Decimal("54.75")
    assert summary["statement_currency"] == "USD"


# 11. The file of one organization never changes the number of another one
def test_another_organization_does_not_get_the_file(db_session, market):
    market["values"] = market_values_with("cash", FY26, "170")
    user = create_test_user(db_session)
    upload_file(db_session, user)

    other = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id + 1)

    # market data only: (500 - 300 - 170) / 1000 x 365
    assert years_of(other)[FY26].working_capital_days == Decimal("10.95")
    assert other["financials"].filled_from_market == []


# ---------------------------------------------------------------------------
# The chat tool
# ---------------------------------------------------------------------------

# 12. The text for the LLM has the number of every year and says how it is counted
def test_the_chat_tool_writes_the_number_and_the_formula(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    text = company_tools.format_summary(summary)

    assert f"working capital days 54.75 {FORMULA}" in text
    # a year without the number says "None": never zero
    assert f"working capital days None {FORMULA}" in text


# 13. After an upload the text also says which items came from the market data
def test_the_chat_tool_names_what_the_market_data_filled(db_session, market):
    user = create_test_user(db_session)
    upload_file(db_session, user)
    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    text = company_tools.format_summary(summary)

    assert f"working capital days 54.75 {FORMULA}" in text
    assert "Not in the file, taken from Test data: current_assets, current_liabilities" in text


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

# 14. The yearly table of the report has the row, from the oldest year to the newest
def test_the_yearly_table_has_the_row(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    table = report_service.yearly_table(summary)

    rows = {row[0]: row[1:] for row in table.rows}
    assert rows["Working capital days"] == ["n/a", "54.75 days"]
    # the row stands next to the other rows about days
    labels = [row[0] for row in table.rows]
    assert labels.index("Working capital days") == len(labels) - 1


# 15. No year has the number: the row is left out
def test_the_yearly_table_has_no_row_without_a_number(db_session, market):
    market["values"] = market_values_without("current_liabilities")
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    labels = [row[0] for row in report_service.yearly_table(summary).rows]

    assert "Working capital days" not in labels
    assert "Revenue" in labels


# 16. With an uploaded file the note of the table names both sources
def test_the_note_of_the_table_names_the_market_data_that_filled_gaps(db_session, market):
    user = create_test_user(db_session)
    upload_file(db_session, user)
    summary = company_service.get_company_summary(db_session, "SAMPLE", user.organization_id)

    table = report_service.yearly_table(summary)

    rows = {row[0]: row[1:] for row in table.rows}
    assert rows["Working capital days"] == ["n/a", "54.75 days"]
    assert table.note.startswith(
        "Calculated by this app from: Screener Excel (uploaded), gaps filled from Test data."
    )


# 17. The source line for the report writer, and the section that may use it.
#     The section "Financial performance" names six items and leaves the rest to the
#     table, so its LLM call does not get this line.
def test_the_fact_is_a_source_but_not_one_of_the_financials_section(db_session, market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")
    material = {}
    report_material_service.add_year_facts(material, summary)

    facts = [source for source in material[FINANCIALS] if source.item == "working_capital_days"]

    # one line: FY2025 has no number, and a missing number gets no line
    assert [fact.text for fact in facts] == [
        "Working capital days, FY2026 (year ended 2026-03-31): 54.75 days"
    ]
    assert facts[0].origin == "Calculated by this app from: Test data"

    section = [one for one in report_graph.SECTIONS if one.key == "financials"][0]
    shown = report_graph.sources_for(section, material)
    assert "working_capital_days" not in [source.item for source in shown]
    assert "revenue" in [source.item for source in shown]


# 18. The check of the written text knows the item by its name: a number of the
#     working capital days must be called so, and no other number may be called so
def test_the_check_of_the_text_knows_the_item():
    year = "FY2026 (year ended 2026-03-31)"
    sources = [
        Source("S1", f"Working capital days, {year}: 5.26 days", "sample", "working_capital_days"),
        Source("S2", f"Cash conversion cycle, {year}: 37.43 days", "sample", "cash_conversion_cycle"),
    ]

    def problems(text: str) -> list[tuple[str, str]]:
        found = report_check_service.check_names(text, sources)
        return [(problem.number, problem.reason) for problem in found]

    def about(name: str) -> str:
        return f"this source is about {name}, but the sentence does not name it"

    assert problems("Working capital days were 5.26 in FY2026 [S1].") == []
    # the number of the working capital days under the name of another item
    assert problems("The cash conversion cycle was 5.26 days in FY2026 [S1].") == [
        ("[S1]", about("Working capital days"))
    ]
    # the number of another item under the name of the working capital days
    assert problems("Working capital days were 37.43 in FY2026 [S2].") == [
        ("[S2]", about("Cash conversion cycle"))
    ]
