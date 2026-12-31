# Tests for the whole way of a bank ratio: annual report -> checks -> database ->
# yearly ratios -> report lines -> chat tool.
# Everything outside is FAKE (test data): the market data, the search, the page text and the LLM.
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.agents import report_graph
from app.integrations import market_data_client, vector_store_client
from app.integrations.market_data_client import CompanyProfile, FinancialValue
from app.models.company import Company
from app.repositories import annual_report_repository
from app.services import (
    annual_report_service,
    company_service,
    llm_service,
    report_material_service,
    report_service,
    search_service,
)
from app.services.annual_report_service import AnnualReportError
from app.services.report_material_service import FINANCIALS
from app.tools.company_tools import format_summary
from tests.test_annual_report_flow import ready_owner
from tests.test_annual_report_service import SampleHit
from tests.test_bank_ratio_service import CURRENT_YEAR_PAGE, NAME_ABOVE_PAGE
from tests.test_companies import fake_market

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
BANK_NAME = "Sample Bank Limited"

COVER_PAGE = "Sample Bank\nAnnual Report 2025-26 (test data)"
BUSINESS_PAGE = "\n".join([
    "STANDALONE FINANCIALS for the year ended 31st March, 2026",
    "Sr. | Particulars | Current Year | Previous Year",
    "iii. | Cost of Deposits (Domestic) | 5.04% | 5.11%",
    "iv. | Net Interest Margin | 2.91% | 3.08%",
])

#    The key ratios table of the management's discussion (SAMPLE page, test data).
#    Its margin row prints the numbers of the notes above: 2.91 and 3.08.
KEY_RATIOS_PAGE = "\n".join([
    "MANAGEMENT DISCUSSION AND ANALYSIS",
    "Key ratios",
    "Particulars | Fiscal 2025 | Fiscal 2026",
    "Net interest margin (%) | 3.08 | 2.91",
    "Cost to income (%)3 | 52.10 | 50.40",
])

ASSET_ANSWER = (
    '{"is_right_page": true, "period_end": "2026-03-31", "numbers": ['
    '{"item": "gross_npa_pct", "quote": "1.49%", "line": "Gross NPA to Gross Advances | 1.49% | 1.82%"}, '
    '{"item": "net_npa_pct", "quote": "0.39%", "line": "Net NPA to Net Advances | 0.39% | 0.47%"}, '
    '{"item": "provision_coverage_pct", "quote": "74.36%", '
    '"line": "Provision Coverage Ratio (PCR) excluding AUCA | 74.36% | 74.42%"}]}'
)
BUSINESS_ANSWER = (
    '{"is_right_page": true, "period_end": "2026-03-31", "numbers": ['
    '{"item": "net_interest_margin_pct", "quote": "2.91%", "line": "iv. | Net Interest Margin | 2.91% | 3.08%"}]}'
)
CAPITAL_ANSWER = (
    '{"is_right_page": true, "period_end": "2026-03-31", "numbers": ['
    '{"item": "capital_adequacy_pct", "quote": "15.40%", "line": "15.40% 14.25%"}]}'
)
WRONG_PAGE_ANSWER = '{"is_right_page": false, "period_end": null, "numbers": []}'


# 1. Everything outside the app, faked, for a bank. Pages: 1 is the cover, 48 a page
#    about all banks of the country, 244 / 269 / 226 the three tables.
@pytest.fixture
def fake_bank(monkeypatch, fake_market):
    state = {"llm_calls": 0, "industry": "Banks - Regional", "name": BANK_NAME, "page_requests": []}

    def profile(ticker):
        now = datetime.now(timezone.utc)
        return CompanyProfile(
            ticker=ticker, name=state["name"], exchange="TEST", currency="INR",
            sector="Financial Services", industry=state["industry"], price=Decimal("50"),
            price_time=now, shares_outstanding=20, week52_high=None, week52_low=None,
            source="Test data", fetched_at=now,
        )

    def values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "net_income", FY26, Decimal("100")),
            FinancialValue("income", "revenue", FY25, Decimal("800")),
            FinancialValue("income", "net_income", FY25, Decimal("70")),
        ]

    def search(db, user, question, document_ids=None):
        if "asset quality" in question:
            return [SampleHit(48), SampleHit(244)]
        if "business ratios" in question:
            return [SampleHit(269)]
        return [SampleHit(226)]

    page_texts = {
        1: COVER_PAGE,
        48: "The net NPA of public sector banks was in the range 0.13% to 0.79%.",
        244: CURRENT_YEAR_PAGE,
        269: BUSINESS_PAGE,
        226: "for the year ended 31st March, 2026\n" + NAME_ABOVE_PAGE,
    }

    def page_text(organization_id, document_id, page_number):
        return page_texts.get(page_number, "")

    # the request for many pages at once: the key ratios table is looked for with it
    def pages_text(organization_id, document_id, first_page, last_page):
        state["page_requests"].append((first_page, last_page))
        return [page_texts.get(number, "") for number in range(first_page, last_page + 1)]

    def ask(db, user, messages, purpose, max_output_tokens=None):
        state["llm_calls"] += 1
        question = messages[1][1]
        if "Gross NPA to Gross Advances |" in question:
            return ASSET_ANSWER
        if "Net Interest Margin |" in question:
            return BUSINESS_ANSWER
        if "(CRAR)" in question:
            return CAPITAL_ANSWER
        return WRONG_PAGE_ANSWER

    monkeypatch.setattr(market_data_client, "get_company_profile", profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", values)
    monkeypatch.setattr(search_service, "search_documents", search)
    monkeypatch.setattr(vector_store_client, "get_page_text", page_text)
    monkeypatch.setattr(vector_store_client, "get_pages_text", pages_text)
    monkeypatch.setattr(llm_service, "ask_llm", ask)
    state["page_texts"] = page_texts
    return state


# 2. Helper: an organization with a user, a document that is ready, and the sample
#    company saved as what the fake market data says it is
def bank_owner(db, state, name: str = "Org A"):
    owner, user = ready_owner(db, name)
    company = db.get(Company, owner[2])
    company.name = state["name"]
    company.industry = state["industry"]
    db.commit()
    return owner, user


def saved_values(db, owner) -> dict:
    saved = annual_report_repository.get_values(db, owner[0], owner[2])
    return {(value.item, value.period_end): value for value in saved}


# 3. The whole flow: the page about all banks is refused, the three tables are read,
#    and every ratio is saved for two years with its page
def test_bank_ratios_are_read_and_saved(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    notes = [(note.group, note.page_number, note.accepted) for note in result.pages]
    assert notes == [
        ("asset quality ratios", 48, False),
        ("asset quality ratios", 244, True),
        ("business ratios", 269, True),
        ("regulatory capital", 226, True),
    ]
    assert fake_bank["llm_calls"] == 4

    saved = saved_values(db_session, owner)
    assert {key: value.value for key, value in saved.items()} == {
        ("gross_npa_pct", FY26): Decimal("1.49"), ("gross_npa_pct", FY25): Decimal("1.82"),
        ("net_npa_pct", FY26): Decimal("0.39"), ("net_npa_pct", FY25): Decimal("0.47"),
        ("provision_coverage_pct", FY26): Decimal("74.36"),
        ("provision_coverage_pct", FY25): Decimal("74.42"),
        ("net_interest_margin_pct", FY26): Decimal("2.91"),
        ("net_interest_margin_pct", FY25): Decimal("3.08"),
        ("capital_adequacy_pct", FY26): Decimal("15.40"),
        ("capital_adequacy_pct", FY25): Decimal("14.25"),
    }
    # the proof: the page, the percentage as printed, and the unit that says "not an amount"
    newest = saved[("capital_adequacy_pct", FY26)]
    assert (newest.page_number, newest.quote, newest.unit) == (226, "15.40%", "percent")
    assert saved[("gross_npa_pct", FY25)].page_number == 244
    # the balance sheet lines of other companies are not looked for in a bank's report
    assert not any(item == "payables" for item, _ in saved)


# 4. A report that does not name the bank is not read, and nothing is paid
def test_report_of_another_bank_is_not_read(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    for page_number in fake_bank["page_texts"]:
        fake_bank["page_texts"][page_number] = fake_bank["page_texts"][page_number].replace(
            "Sample Bank", "Another Bank"
        )

    with pytest.raises(AnnualReportError, match="does not name Sample Bank Limited"):
        annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert fake_bank["llm_calls"] == 0
    assert saved_values(db_session, owner) == {}


# 5. A lender that is not a bank, or an insurer: nothing is read yet and nothing is paid
def test_other_lenders_are_not_read(db_session, fake_bank):
    fake_bank["industry"] = "Insurance - Life"
    owner, user = bank_owner(db_session, fake_bank)

    with pytest.raises(AnnualReportError, match="not a bank"):
        annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert fake_bank["llm_calls"] == 0


# 6. A net NPA ratio above the gross one: both are taken out, the rest is saved
def test_impossible_npa_ratios_are_not_saved(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][244] = CURRENT_YEAR_PAGE.replace(
        "Net NPA to Net Advances | 0.39% | 0.47%", "Net NPA to Net Advances | 3.90% | 0.47%"
    )
    answer = ASSET_ANSWER.replace("0.39%", "3.90%")
    old_ask = llm_service.ask_llm

    def ask(db, user, messages, purpose, max_output_tokens=None):
        if "Gross NPA to Gross Advances |" in messages[1][1]:
            fake_bank["llm_calls"] += 1
            return answer
        return old_ask(db, user, messages, purpose, max_output_tokens)

    llm_service.ask_llm = ask
    try:
        annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    finally:
        llm_service.ask_llm = old_ask

    saved = saved_values(db_session, owner)
    # the year that cannot be true has neither ratio; the year before has both
    assert ("gross_npa_pct", FY26) not in saved and ("net_npa_pct", FY26) not in saved
    assert ("gross_npa_pct", FY25) in saved and ("net_npa_pct", FY25) in saved
    assert ("provision_coverage_pct", FY26) in saved


# 7. The saved ratios show up in the yearly ratios, as printed and with two decimals
def test_summary_shows_the_bank_ratios(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    newest, previous = summary["years"][0], summary["years"][1]
    assert summary["is_lender"]
    assert (newest.gross_npa_pct, newest.net_npa_pct) == (Decimal("1.49"), Decimal("0.39"))
    assert str(newest.capital_adequacy_pct) == "15.40"
    assert previous.net_interest_margin_pct == Decimal("3.08")
    assert summary["annual_report_pages"][("gross_npa_pct", FY26)] == 244
    # another organization sees none of it
    other, _ = bank_owner(db_session, fake_bank, "Org B")
    other_summary = company_service.get_company_summary(db_session, "SAMPLE", other[0])
    assert other_summary["years"][0].gross_npa_pct is None
    assert other_summary["annual_report_pages"] == {}


# 8. The lines of the report: one per ratio and year, with the page as origin, and
#    the change from year to year
def test_report_lines_name_the_page(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    material = {}
    report_material_service.add_year_facts(material, summary)
    report_material_service.add_year_changes(material, summary)
    by_text = {source.text: source for source in material[FINANCIALS]}

    line = by_text["Gross NPA ratio, FY2026 (year ended 2026-03-31): 1.49%"]
    assert line.origin == "Uploaded annual report of the bank, page 244, as printed"
    assert line.item == "gross_npa_pct"
    line = by_text["Capital adequacy ratio, FY2025 (year ended 2025-03-31): 14.25%"]
    assert line.origin == "Uploaded annual report of the bank, page 226, as printed"
    change = by_text[
        "Change: Net NPA ratio fell from 0.47% in FY2025 (year ended 2025-03-31) "
        "to 0.39% in FY2026 (year ended 2026-03-31)"
    ]
    assert change.origin == "Uploaded annual report of the bank, page 244, as printed"
    # a number we calculated ourselves keeps its own origin. The annual report is not
    # named there: only printed ratios came from it, nothing that went into a calculation.
    assert by_text["Revenue growth, FY2026 (year ended 2026-03-31): 25.00%"].origin == (
        "Calculated by this app from: Test data"
    )


# 9. The yearly table shows the five rows and says that they are printed, not calculated
def test_yearly_table_shows_the_bank_rows(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    table = report_service.yearly_table(summary)

    rows = {row[0]: row[1:] for row in table.rows}
    assert rows["Gross NPA ratio"] == ["1.82%", "1.49%"]
    assert rows["Capital adequacy ratio"] == ["14.25%", "15.40%"]
    assert "printed in the uploaded annual report of the bank" in table.note

    # without the annual report: no bank rows and no such sentence
    other, _ = bank_owner(db_session, fake_bank, "Org B")
    table = report_service.yearly_table(company_service.get_company_summary(db_session, "SAMPLE", other[0]))
    assert "Gross NPA ratio" not in {row[0] for row in table.rows}
    assert "printed in the uploaded annual report" not in table.note


# 10. The financials section of the report: a bank with ratios gets the bank's task
#     and items; every other company keeps the usual ones
def test_bank_gets_its_own_financials_section(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])
    material = {}
    report_material_service.add_year_facts(material, summary)

    section = report_graph.sections_to_write(material)[0]

    assert section.key == "financials"
    assert "gross NPA ratio" in section.task and "cash conversion cycle" not in section.task
    assert section.items == report_graph.BANK_FINANCIALS_ITEMS
    shown = {source.item for source in report_graph.sources_for(section, material)}
    assert {"gross_npa_pct", "net_npa_pct", "capital_adequacy_pct", "revenue"} <= shown
    assert "revenue_growth_pct" not in shown

    # the same company without its annual report
    other, _ = bank_owner(db_session, fake_bank, "Org B")
    material = {}
    report_material_service.add_year_facts(
        material, company_service.get_company_summary(db_session, "SAMPLE", other[0])
    )
    section = report_graph.sections_to_write(material)[0]
    assert "cash conversion cycle" in section.task
    assert section is report_graph.SECTIONS[0]


# 11. The chat tool text gives the bank ratios with the words "as printed", and gives
#     nothing about them when there are none
def test_tool_text_shows_the_bank_ratios(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    text = format_summary(company_service.get_company_summary(db_session, "SAMPLE", owner[0]))

    assert "gross NPA ratio 1.49%, net NPA ratio 0.39%" in text
    assert "capital adequacy ratio 15.40%" in text
    assert "as printed in the uploaded annual report, not calculated" in text
    assert "Source: gross_npa_pct (year ended 2026-03-31): Annual report (uploaded), page 244" in text

    other, _ = bank_owner(db_session, fake_bank, "Org B")
    text = format_summary(company_service.get_company_summary(db_session, "SAMPLE", other[0]))
    assert "NPA" not in text


# 12. The check of the report knows the bank items by their names
def test_report_check_knows_the_bank_names():
    from app.services.report_check_service import ITEM_PATTERNS

    assert ITEM_PATTERNS["gross_npa_pct"].search("The gross NPA ratio was 1.49%")
    assert ITEM_PATTERNS["net_npa_pct"].search("Net NPAs stood at 0.39%")
    assert ITEM_PATTERNS["capital_adequacy_pct"].search("a capital adequacy ratio of 15.40%")
    assert ITEM_PATTERNS["net_interest_margin_pct"].search("the net interest margin of 2.91%")
    assert ITEM_PATTERNS["provision_coverage_pct"].search("provision coverage ratio of 74.36%")
    # the net interest margin is not the net margin, and the other way round
    assert not ITEM_PATTERNS["net_margin_pct"].search("the net interest margin of 2.91%")
    assert not ITEM_PATTERNS["net_interest_margin_pct"].search("the net margin of 10.00%")
    assert not ITEM_PATTERNS["gross_npa_pct"].search("Net NPAs stood at 0.39%")


# 13. The key ratios table: found by code on a page no search suggested, tied to the
#     margin of the notes, saved with its page. No LLM call is added for it.
def test_cost_to_income_is_read_from_the_key_ratios_table(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    notes = [(note.group, note.page_number, note.accepted) for note in result.pages]
    assert notes == [
        ("asset quality ratios", 48, False),
        ("asset quality ratios", 244, True),
        ("business ratios", 269, True),
        ("regulatory capital", 226, True),
        ("key ratios", 117, True),
    ]
    assert fake_bank["llm_calls"] == 4
    # every page of the report was looked at (270 pages), fifty in one request
    assert fake_bank["page_requests"] == [
        (1, 50), (51, 100), (101, 150), (151, 200), (201, 250), (251, 270),
    ]

    saved = saved_values(db_session, owner)
    newest = saved[("cost_to_income_pct", FY26)]
    assert (newest.value, newest.page_number, newest.quote, newest.unit) == (
        Decimal("50.40"), 117, "50.40", "percent",
    )
    assert saved[("cost_to_income_pct", FY25)].value == Decimal("52.10")
    # the five ratios of the notes are there as before
    assert len(saved) == 12 and saved[("net_interest_margin_pct", FY26)].value == Decimal("2.91")


# 14. A key ratios table that prints another margin than the notes is not the bank's:
#     its numbers are not saved, and the note of the page says why
def test_key_table_with_another_margin_is_not_saved(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE.replace("| 3.08 | 2.91", "| 3.28 | 3.11")

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    last = result.pages[-1]
    assert (last.group, last.page_number, last.accepted) == ("key ratios", 117, False)
    assert "not tied to the notes" in last.reason
    saved = saved_values(db_session, owner)
    assert not any(item == "cost_to_income_pct" for item, _ in saved)
    assert len(saved) == 10


# 15. Without a margin from the notes no table can be tied, so no page is fetched
def test_no_margin_from_the_notes_means_no_look_for_the_table(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE
    # the page of the business ratios holds nothing: the fake LLM says "wrong page"
    fake_bank["page_texts"][269] = "Sample Bank: a page about its branches"

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert fake_bank["page_requests"] == []
    assert not any(note.group == "key ratios" for note in result.pages)
    assert not any(item == "cost_to_income_pct" for item, _ in saved_values(db_session, owner))


# 16. Two pages: the same numbers are saved once, with the first page. Different
#     numbers mean two tables, and none of them is used.
def test_key_table_on_two_pages(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE
    fake_bank["page_texts"][130] = KEY_RATIOS_PAGE

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    key_notes = [(note.page_number, note.accepted) for note in result.pages if note.group == "key ratios"]
    assert key_notes == [(117, True), (130, True)]
    saved = saved_values(db_session, owner)
    assert saved[("cost_to_income_pct", FY26)].page_number == 117
    assert len(saved) == 12

    # another organization, the second page with another number for the newest year
    other, other_user = bank_owner(db_session, fake_bank, "Org B")
    fake_bank["page_texts"][130] = KEY_RATIOS_PAGE.replace("| 52.10 | 50.40", "| 52.10 | 55.55")

    result = annual_report_service.read_annual_report(db_session, other_user, "SAMPLE", other[3])

    key_notes = [note for note in result.pages if note.group == "key ratios"]
    assert [(note.page_number, note.accepted) for note in key_notes] == [(117, False), (130, False)]
    assert all(note.reason == annual_report_service.TWO_PAGES_DIFFER for note in key_notes)
    saved = saved_values(db_session, other)
    # neither year of the ratio is saved; the ratios of the notes are
    assert not any(item == "cost_to_income_pct" for item, _ in saved)
    assert len(saved) == 10


# 17. The vector store fails while the pages are looked at: the ratios of the notes
#     are paid for and are kept; the table is left out, and the notes say so
def test_vector_store_failure_keeps_the_ratios_of_the_notes(db_session, fake_bank, monkeypatch):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE

    def broken_pages_text(organization_id, document_id, first_page, last_page):
        # the table was already found on page 117; the pages from 201 on cannot be read
        if first_page > 200:
            raise vector_store_client.VectorStoreError("The pages could not be read")
        return [fake_bank["page_texts"].get(number, "") for number in range(first_page, last_page + 1)]

    monkeypatch.setattr(vector_store_client, "get_pages_text", broken_pages_text)

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    key_notes = [note for note in result.pages if note.group == "key ratios"]
    assert [(note.page_number, note.accepted) for note in key_notes] == [(117, False), (201, False)]
    assert all(note.reason == annual_report_service.KEY_PAGES_NOT_READ for note in key_notes)
    saved = saved_values(db_session, owner)
    assert not any(item == "cost_to_income_pct" for item, _ in saved)
    assert len(saved) == 10


# 18. The sixth ratio shows up like the other five: yearly ratios, table, report
#     lines and chat tool. The note of the table names the rows that are shown.
def test_cost_to_income_shows_up_everywhere(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    fake_bank["page_texts"][117] = KEY_RATIOS_PAGE
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    assert str(summary["years"][0].cost_to_income_pct) == "50.40"
    assert summary["annual_report_pages"][("cost_to_income_pct", FY26)] == 117

    table = report_service.yearly_table(summary)
    rows = {row[0]: row[1:] for row in table.rows}
    assert rows["Cost to income ratio"] == ["52.10%", "50.40%"]
    assert "The rows from Gross NPA ratio to Cost to income ratio are printed" in table.note

    material = {}
    report_material_service.add_year_facts(material, summary)
    report_material_service.add_year_changes(material, summary)
    by_text = {source.text: source for source in material[FINANCIALS]}
    line = by_text["Cost to income ratio, FY2026 (year ended 2026-03-31): 50.40%"]
    assert line.origin == "Uploaded annual report of the bank, page 117, as printed"
    assert line.item == "cost_to_income_pct"
    assert (
        "Change: Cost to income ratio fell from 52.10% in FY2025 (year ended 2025-03-31) "
        "to 50.40% in FY2026 (year ended 2026-03-31)"
    ) in by_text
    # the section of a bank gives the line to the LLM
    section = report_graph.sections_to_write(material)[0]
    assert "cost to income ratio" in section.task
    assert "cost_to_income_pct" in {source.item for source in report_graph.sources_for(section, material)}

    assert "cost to income ratio 50.40%" in format_summary(summary)


# 19. A bank whose report prints no key ratios table: the table and its note name
#     the five rows of the notes only
def test_note_names_only_the_rows_that_are_shown(db_session, fake_bank):
    owner, user = bank_owner(db_session, fake_bank)
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    table = report_service.yearly_table(summary)

    assert "Cost to income ratio" not in {row[0] for row in table.rows}
    assert "The rows from Gross NPA ratio to Capital adequacy ratio are printed" in table.note
    assert "cost to income" not in format_summary(summary)

    # one row alone is named alone
    for year in summary["years"]:
        for field in report_material_service.BANK_FIELDS - {"net_interest_margin_pct"}:
            setattr(year, field, None)
    assert report_material_service.bank_ratio_note(summary) == (
        " The row Net interest margin is printed in the uploaded annual report of the bank; "
        "this app did not calculate it."
    )


# 20. The check of the report knows the new name, and a wrong number under it is refused
def test_report_check_knows_cost_to_income():
    from app.services.report_check_service import ITEM_PATTERNS

    pattern = ITEM_PATTERNS["cost_to_income_pct"]
    assert pattern.search("The cost to income ratio fell to 50.40%")
    assert pattern.search("a cost-to-income ratio of 50.40%")
    assert pattern.search("Cost to income was 50.40%")
    # the names of other items are not this one, and the other way round
    assert not pattern.search("Net income rose and costs fell")
    assert not ITEM_PATTERNS["net_income"].search("The cost to income ratio fell to 50.40%")
    assert not ITEM_PATTERNS["revenue"].search("The cost to income ratio fell to 50.40%")
