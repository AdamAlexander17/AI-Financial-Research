# Tests for report_service: the data of a report, its tables and the finished report.
# Sample data only: the market data and the LLM are replaced by fakes, nothing goes out.

# 1. Imports
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.integrations import llm_client, market_data_client
from app.integrations.market_data_client import (
    CompanyProfile,
    FinancialValue,
    MarketDataError,
    PeerList,
    PeerMatch,
)
from app.models.organization import Organization
from app.models.user import User
from app.repositories import financial_upload_repository
from app.services import company_service, peer_service, report_service, valuation_service
from app.services.report_industry_service import NOT_SET_UP as NO_WEB_SEARCH
from app.services.report_overview_service import NO_DOCUMENT
from tests.test_report_graph import scripted_llm
from tests.test_usage import create_test_user

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)
FY24 = date(2024, 3, 31)


# 2. FAKE market data (tests only). "setup" changes what it gives.
@pytest.fixture
def sample_market(monkeypatch):
    setup = {"industry": "Auto Parts", "years": 3, "peers": ["ONE", "TWO", "THREE"]}

    def fake_profile(ticker):
        return CompanyProfile(
            ticker=ticker,
            name=f"{ticker} Company (test data)",
            exchange="TEST",
            currency="INR",
            sector="Sample Sector",
            industry=setup["industry"],
            # no country unless a test sets one (the industry section needs it)
            country=setup.get("country"),
            price=Decimal("1000"),
            price_time=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
            shares_outstanding=10,
            week52_high=Decimal("1200"),
            week52_low=Decimal("800"),
            source="Test data",
            fetched_at=datetime(2026, 12, 25, 6, 30, tzinfo=timezone.utc),
            financial_currency="INR",
        )

    def fake_values(ticker):
        values = [
            FinancialValue("income", "revenue", FY26, Decimal("12100000000")),
            FinancialValue("income", "net_income", FY26, Decimal("1210000000")),
            FinancialValue("income", "eps_basic", FY26, Decimal("50")),
            FinancialValue("balance", "total_equity", FY26, Decimal("10000000000")),
            FinancialValue("income", "revenue", FY25, Decimal("11000000000")),
            FinancialValue("income", "net_income", FY25, Decimal("1100000000")),
            FinancialValue("income", "revenue", FY24, Decimal("10000000000")),
            FinancialValue("income", "net_income", FY24, Decimal("500000000")),
        ]
        # fewer years: not enough history for an estimate
        if setup["years"] == 2:
            values = [value for value in values if value.period_end != FY24]
        return values

    def fake_find_peers(ticker):
        peers = []
        for peer in setup["peers"]:
            peers.append(PeerMatch(ticker=peer, name=peer, market_cap=Decimal("9000")))
        return PeerList(method="same industry, similar size", peers=peers)

    monkeypatch.setattr(market_data_client, "get_company_profile", fake_profile)
    monkeypatch.setattr(market_data_client, "get_financial_values", fake_values)
    monkeypatch.setattr(market_data_client, "find_peers", fake_find_peers)
    return setup


# 3. Texts the fake LLM gives. They hold no number, so they pass every check;
#    [S1] is the first source line (the company).
PLAIN = "The company is described in the tables."
CITED = "The company is named in the key data [S1]."
FOUR_PLAIN = [PLAIN, PLAIN, PLAIN, PLAIN]


def section_keys(report) -> list[str]:
    return [section.key for section in report.sections]


def section_of(report, key: str):
    for section in report.sections:
        if section.key == key:
            return section
    raise AssertionError(f"no section {key}")


# ---------------------------------------------------------------------------
# The data of a report
# ---------------------------------------------------------------------------

# 4. Everything is there
def test_all_the_data_is_gathered(db_session, sample_market):
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.summary["company"].ticker == "SAMPLE"
    assert len(data.comparison.peers) == 3
    assert len(data.estimates.estimates.scenarios) == 3
    assert data.missing == []


# 5. A missing part gets a reason, and the rest is still there
def test_no_peers_found_is_said(db_session, sample_market):
    sample_market["peers"] = []
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.comparison is None
    assert data.missing == [report_service.NO_PEERS]
    assert data.estimates is not None


def test_peer_data_that_fails_is_said(db_session, sample_market, monkeypatch):
    def failing(db, ticker, organization_id):
        raise MarketDataError("down (test data)")

    monkeypatch.setattr(peer_service, "get_peer_comparison", failing)
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.comparison is None
    assert data.missing == [report_service.NO_PEER_DATA]
    # the estimates still work: they only lose the peer P/E
    assert data.estimates is not None


def test_too_short_a_history_is_said(db_session, sample_market):
    sample_market["years"] = 2
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.estimates is None
    assert data.missing == [report_service.NO_ESTIMATES]


def test_a_bank_without_estimates_gets_its_own_reason(db_session, sample_market):
    sample_market["industry"] = "Banks - Regional"
    sample_market["years"] = 2
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.missing == [report_service.NO_LENDER_ESTIMATES]


def test_estimate_data_that_fails_is_said(db_session, sample_market, monkeypatch):
    def failing(db, ticker, organization_id):
        raise MarketDataError("down (test data)")

    monkeypatch.setattr(valuation_service, "get_estimate_report", failing)
    user = create_test_user(db_session)

    data = report_service.gather_report_data(db_session, "SAMPLE", user.organization_id)

    assert data.estimates is None
    assert data.missing == [report_service.NO_ESTIMATE_DATA]


def test_an_unknown_company_stops_the_report(db_session, sample_market, monkeypatch):
    def not_found(ticker):
        raise market_data_client.CompanyNotFoundError("Company not found: NOPE")

    monkeypatch.setattr(market_data_client, "get_company_profile", not_found)
    user = create_test_user(db_session)

    with pytest.raises(market_data_client.CompanyNotFoundError):
        report_service.gather_report_data(db_session, "NOPE", user.organization_id)


# ---------------------------------------------------------------------------
# The tables
# ---------------------------------------------------------------------------

# 6. A cell
def test_a_missing_value_is_written_as_not_available():
    assert report_service.cell(None, "money", "INR") == "n/a"
    assert report_service.cell(Decimal("12100000000"), "money", "INR") == "1,210.00 crore"
    assert report_service.cell(Decimal("12.5"), "percent", None) == "12.5%"


# 7. Key data
def test_the_key_data_table(db_session, sample_market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    table = report_service.key_data_table(summary)

    rows = dict(table.rows)
    assert table.columns == ["Item", "Value"]
    assert rows["Company"] == "SAMPLE Company (test data) (SAMPLE)"
    assert rows["Industry"] == "Auto Parts"
    assert rows["Currency of the share price"] == "INR"
    assert rows["Currency of the financial statements"] == "INR"
    assert rows["Share price on 2026-12-24"] == "1,000.00"
    assert rows["Market cap"] == "0.00 crore"
    assert rows["P/E on the EPS of FY2026 (year ended 2026-03-31)"] == "20.00"
    # no quarters in the sample data
    assert rows["Trailing P/E"] == "n/a"
    assert table.note == "Source: Test data, fetched at 2026-12-25 06:30 UTC."


# 8. The years
def test_the_yearly_table_runs_from_the_oldest_year_to_the_newest(db_session, sample_market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    table = report_service.yearly_table(summary)

    assert table.columns == [
        "Item",
        "FY2024 (year ended 2024-03-31)",
        "FY2025 (year ended 2025-03-31)",
        "FY2026 (year ended 2026-03-31)",
    ]
    rows = {row[0]: row[1:] for row in table.rows}
    assert rows["Revenue"] == ["1,000.00 crore", "1,100.00 crore", "1,210.00 crore"]
    assert rows["Net margin"] == ["5.00%", "10.00%", "10.00%"]
    # the first year has no year before it
    assert rows["Revenue growth"] == ["n/a", "10.00%", "10.00%"]
    assert table.note == "Calculated by this app from: Test data. Money amounts are in INR."


def test_a_row_without_any_number_is_left_out(db_session, sample_market):
    summary = company_service.get_company_summary(db_session, "SAMPLE")

    labels = [row[0] for row in report_service.yearly_table(summary).rows]

    # the sample data has no EBITDA, no debt and no inventory
    assert "EBITDA" not in labels
    assert "Inventory days" not in labels
    assert "Revenue" in labels


# 9. The peers
def test_the_peer_table_has_the_company_its_peers_and_the_median(db_session, sample_market):
    user = create_test_user(db_session)
    comparison = peer_service.get_peer_comparison(db_session, "SAMPLE", user.organization_id)

    table = report_service.peer_table(comparison)

    assert table.columns[:4] == ["Company", "Year ended", "Market cap", "P/E"]
    assert [row[0] for row in table.rows] == [
        "SAMPLE Company (test data) (SAMPLE)",
        "ONE Company (test data) (ONE)",
        "TWO Company (test data) (TWO)",
        "THREE Company (test data) (THREE)",
        "Peer median",
    ]
    assert table.rows[0][1] == "2026-03-31"
    assert table.rows[0][3] == "20.00"
    # the median has no year and no market cap
    assert table.rows[-1][1:4] == ["", "", "20.00"]
    assert "chosen automatically by this app (method: same industry, similar size)" in table.note
    assert "Share prices of 2026-12-24." in table.note


# 10. The estimates
def test_the_estimate_tables_show_both_sets_and_their_grids(db_session, sample_market):
    user = create_test_user(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", user.organization_id)

    tables = report_service.all_estimate_tables(report)

    titles = [table.title for table in tables]
    assert titles[0] == "Estimate for FY2027 (year ended 2027-03-31)"
    assert titles[1] == "Estimate: valuation grid"
    first = tables[0]
    assert [row[0] for row in first.rows] == ["bear", "base", "bull"]
    assert first.columns[-1] == "EPS"
    assert "These are estimates calculated by this app, not facts." in first.note
    assert "Revenue, net income and EPS are in INR." in first.note
    grid = tables[1]
    assert grid.columns[:3] == ["Case", "EPS", "EPS x own current P/E (20.00)"]
    assert "Not a price target and not investment advice." in grid.note


def test_no_grid_table_without_a_pe(db_session, sample_market):
    user = create_test_user(db_session)
    report = valuation_service.get_estimate_report(db_session, "SAMPLE", user.organization_id)
    # as for a company whose statements are in another currency than its price
    for row in report.grid:
        row.cells = []

    tables = report_service.estimate_tables(
        "Estimate", report.estimates, report.grid, report.currency, report.note
    )

    assert [table.title for table in tables] == ["Estimate for FY2027 (year ended 2027-03-31)"]


# ---------------------------------------------------------------------------
# The finished report
# ---------------------------------------------------------------------------

# 11. All parts, in the order of the report
def test_the_report_has_every_section_in_reading_order(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "sample")

    assert report.ticker == "SAMPLE"
    assert report.company_name == "SAMPLE Company (test data)"
    assert section_keys(report) == ["summary", "financials", "peers", "estimates"]
    assert [section.title for section in report.sections] == [
        "Summary", "Financial performance", "Peer comparison", "Estimates and valuation",
    ]
    assert [section.text for section in report.sections] == FOUR_PLAIN
    assert [table.title for table in section_of(report, "summary").tables] == ["Key data"]
    assert len(section_of(report, "financials").tables) == 1
    assert len(section_of(report, "peers").tables) == 1
    assert len(section_of(report, "estimates").tables) == 4
    # no annual report is linked to the company in these tests, so the business
    # overview is missing (see test_report_overview.py). And no test may search the
    # web (see conftest), so the industry section is missing too
    # (see test_report_industry.py).
    assert report.missing == [NO_DOCUMENT, NO_WEB_SEARCH]
    assert report.rewrites == 0
    assert report.level == report_service.LEVEL_MARKET
    assert report.generated_at.tzinfo is not None


# 12. Source tags become footnotes
def test_source_tags_become_footnotes(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    # written in this order: financials, peers, estimates, summary
    scripted_llm["answers"] = [CITED, PLAIN, PLAIN, PLAIN]

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert section_of(report, "financials").text == "The company is named in the key data [1]."
    assert len(report.footnotes) == 1
    footnote = report.footnotes[0]
    assert footnote.number == 1
    assert footnote.origin == "Test data, fetched at 2026-12-25 06:30 UTC"
    assert footnote.lines[0].startswith("Company: SAMPLE Company (test data) (SAMPLE)")
    # no source tag is left anywhere in the report
    for section in report.sections:
        assert "[S" not in section.text


# 13. Text that does not pass the checks never reaches the report; the tables stay
def test_text_that_fails_the_checks_is_left_out_and_said(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    wrong = "Revenue was 9,999.99 crore."
    scripted_llm["answers"] = [wrong, PLAIN, PLAIN, PLAIN, wrong, wrong]

    report = report_service.build_report(db_session, user, "SAMPLE")

    financials = section_of(report, "financials")
    assert financials.text == ""
    assert financials.removed_paragraphs == 1
    assert len(financials.tables) == 1
    assert report.missing == [
        NO_DOCUMENT, NO_WEB_SEARCH, report_service.no_text("Financial performance"),
    ]
    assert report.rewrites == 2
    assert "9,999.99" not in str(report.sections)
    # the disclosures say how much was removed
    assert "Paragraphs that did not pass were removed (1 in this report)." in report.disclosures[3]


# 14. A part without data has no section, and the report says why
def test_a_report_without_peers_and_estimates(db_session, sample_market, scripted_llm):
    sample_market["peers"] = []
    sample_market["years"] = 2
    user = create_test_user(db_session)
    scripted_llm["answers"] = [PLAIN, PLAIN]

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert section_keys(report) == ["summary", "financials"]
    assert report.missing == [
        report_service.NO_PEERS, report_service.NO_ESTIMATES, NO_DOCUMENT, NO_WEB_SEARCH,
    ]
    # only two texts were asked for: nothing is written about a part without data
    assert len(scripted_llm["calls"]) == 2


# 15. The disclosures are fixed text
def test_the_disclosures_are_always_there(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    text = " ".join(report.disclosures)
    assert "It is not investment advice." in text
    assert "no buy, sell or hold opinion and no price target" in text
    assert "written by an AI language model" in text
    assert "removed (0 in this report)" in text
    assert report.disclosures == report_service.build_disclosures(0)


# 16. Notes about the data reach the report, also those of a peer
def test_the_notes_of_the_company_and_of_its_peers_are_in_the_report(
    db_session, sample_market, scripted_llm, monkeypatch
):
    sample_market["industry"] = "Banks - Regional"
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(FOUR_PLAIN)
    real_summary = company_service.get_company_summary

    def summary_with_a_warning(db, ticker, organization_id=None):
        summary = real_summary(db, ticker, organization_id)
        if ticker == "TWO":
            summary["warnings"] = ["two equity figures (test data)"]
        return summary

    monkeypatch.setattr(company_service, "get_company_summary", summary_with_a_warning)

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert report.notes[0] == company_service.LENDER_NOTE
    assert report.notes[-1] == "TWO Company (test data) (TWO): two equity figures (test data)"


# 17. Only the files of the user's own organization are used
def test_the_report_uses_only_the_files_of_the_users_own_organization(
    db_session, sample_market, scripted_llm
):
    owner = create_test_user(db_session)
    company = company_service.get_company(db_session, "SAMPLE")
    financial_upload_repository.save_upload(
        db_session,
        organization_id=owner.organization_id,
        company_id=company.id,
        uploaded_by=owner.id,
        filename="sample.xlsx",
        file_hash="0" * 64,
        company_name_in_file="Sample",
        source="Screener Excel (uploaded)",
        values=[FinancialValue("income", "revenue", FY26, Decimal("12100000000"))],
    )
    other_organization = Organization(name="Other Org (test data)")
    db_session.add(other_organization)
    db_session.flush()
    outsider = User(
        email="outsider@example.com",
        hashed_password="x",
        full_name="Outsider (test data)",
        organization_id=other_organization.id,
        role=owner.role,
    )
    db_session.add(outsider)
    db_session.commit()

    scripted_llm["answers"] = list(FOUR_PLAIN) * 2
    own = report_service.build_report(db_session, owner, "SAMPLE")
    foreign = report_service.build_report(db_session, outsider, "SAMPLE")

    assert own.level == report_service.LEVEL_FILE
    assert foreign.level == report_service.LEVEL_MARKET
    # with a file the report stands on two bases, and says so; without one it does not
    assert report_service.TWO_BASES_NOTE in own.notes
    assert report_service.TWO_BASES_NOTE not in foreign.notes
    assert "Screener Excel (uploaded)" in section_of(own, "financials").tables[0].note
    assert "Screener Excel" not in str(foreign)


# 17b. Two bases, two values. A real report (Infosys, 30 Dec 2026) gave a revenue growth
#      of 9.61% from the uploaded file and of 9.27% from the peer table, two sentences
#      apart. The notes now name every ratio that differs, with both values.
def upload_numbers(db_session, user, revenue_fy26: str, net_income_fy26: str):
    company = company_service.get_company(db_session, "SAMPLE")
    financial_upload_repository.save_upload(
        db_session,
        organization_id=user.organization_id,
        company_id=company.id,
        uploaded_by=user.id,
        filename="sample.xlsx",
        file_hash="1" * 64,
        company_name_in_file="Sample",
        source="Screener Excel (uploaded)",
        values=[
            FinancialValue("income", "revenue", FY26, Decimal(revenue_fy26)),
            FinancialValue("income", "net_income", FY26, Decimal(net_income_fy26)),
            FinancialValue("income", "revenue", FY25, Decimal("11000000000")),
        ],
    )
    db_session.commit()


def test_the_notes_name_the_ratios_that_differ_between_the_two_bases(
    db_session, sample_market, scripted_llm
):
    user = create_test_user(db_session)
    # the file says 13,000 million of revenue and 1,430 million of net income,
    # the market data 12,100 million and 1,210 million
    upload_numbers(db_session, user, "13000000000", "1430000000")
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    place = report.notes.index(report_service.TWO_BASES_NOTE)
    assert report.notes[place + 1] == (
        "For FY2026 (year ended 2026-03-31) these ratios of the company differ between "
        "the two: revenue growth 18.18% in the yearly table and 10.00% in the peer table; "
        "net margin 11.00% in the yearly table and 10.00% in the peer table."
    )
    # a ratio that only one of the two tables has is not named (the file gives no equity)
    assert "ROE" not in report.notes[place + 1]


def test_ratios_that_agree_are_not_named(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    # the file and the market data say the same
    upload_numbers(db_session, user, "12100000000", "1210000000")
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert report_service.TWO_BASES_NOTE in report.notes
    assert not [note for note in report.notes if "differ between the two" in note]


#      Helpers: one row of a table (test data) with only the fields the note reads,
#      and the data of a report with one such row in each of the two tables
def table_row(**values):
    from types import SimpleNamespace

    row = {
        "period_end": FY26, "revenue_growth_pct": None, "ebitda_margin_pct": None,
        "net_margin_pct": None, "roe_pct": None, "debt_to_equity": None,
    }
    row.update(values)
    return SimpleNamespace(**row)


def two_tables(yearly_row, peer_row):
    from types import SimpleNamespace

    return SimpleNamespace(
        summary={"years": [yearly_row]}, comparison=SimpleNamespace(company=peer_row)
    )


def test_every_ratio_of_the_two_tables_is_looked_at():
    from types import SimpleNamespace

    expected = {
        "revenue_growth_pct": "revenue growth 9.61% in the yearly table and 9.27% in the peer table",
        "ebitda_margin_pct": "EBITDA margin 9.61% in the yearly table and 9.27% in the peer table",
        "net_margin_pct": "net margin 9.61% in the yearly table and 9.27% in the peer table",
        "roe_pct": "ROE 9.61% in the yearly table and 9.27% in the peer table",
        "debt_to_equity": "debt to equity ratio 9.61 in the yearly table and 9.27 in the peer table",
    }
    for field_name, pair in expected.items():
        data = two_tables(
            table_row(**{field_name: Decimal("9.61")}),
            table_row(**{field_name: Decimal("9.27")}),
        )
        assert report_service.two_bases_differences(data) == (
            "For FY2026 (year ended 2026-03-31) these ratios of the company differ between "
            "the two: " + pair + "."
        )

    # no year in the yearly table: nothing to compare
    empty = SimpleNamespace(summary={"years": []}, comparison=SimpleNamespace(company=table_row()))
    assert report_service.two_bases_differences(empty) == ""


def test_two_values_are_compared_as_numbers():
    # 9.6 and 9.60 are one value, however they are written: the note names no pair
    same = two_tables(
        table_row(revenue_growth_pct=Decimal("9.6")),
        table_row(revenue_growth_pct=Decimal("9.60")),
    )
    assert report_service.two_bases_differences(same) == ""

    # the smallest difference the tables can show is named
    other = two_tables(
        table_row(revenue_growth_pct=Decimal("9.61")),
        table_row(revenue_growth_pct=Decimal("9.62")),
    )
    assert "revenue growth 9.61% in the yearly table and 9.62% in the peer table" in (
        report_service.two_bases_differences(other)
    )


def test_a_difference_behind_the_second_place_is_not_named(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    # the file is 100 rupees away from the market data: growth and margin differ far
    # behind the second decimal place. Every ratio is rounded to two places when it
    # is calculated, so both tables hold the same numbers and no pair is named
    upload_numbers(db_session, user, "12100000100", "1210000000")
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert report_service.TWO_BASES_NOTE in report.notes
    assert not [note for note in report.notes if "differ between the two" in note]


def test_ratios_of_two_different_years_are_not_compared(db_session, sample_market, scripted_llm):
    user = create_test_user(db_session)
    # the file already holds the year to March 2027; the market data ends with March
    # 2026. The two tables differ because their years do, and no pair is named.
    fy27 = date(2027, 3, 31)
    company = company_service.get_company(db_session, "SAMPLE")
    financial_upload_repository.save_upload(
        db_session,
        organization_id=user.organization_id,
        company_id=company.id,
        uploaded_by=user.id,
        filename="sample.xlsx",
        file_hash="2" * 64,
        company_name_in_file="Sample",
        source="Screener Excel (uploaded)",
        values=[
            FinancialValue("income", "revenue", fy27, Decimal("15000000000")),
            FinancialValue("income", "net_income", fy27, Decimal("1800000000")),
            FinancialValue("income", "revenue", FY26, Decimal("12100000000")),
        ],
    )
    db_session.commit()
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    assert report_service.TWO_BASES_NOTE in report.notes
    assert not [note for note in report.notes if "differ between the two" in note]
    # the newest year of the yearly table really is the year of the file
    yearly = [table for section in report.sections for table in section.tables
              if table.title == "Financial performance by year"][0]
    assert yearly.columns[-1] == "FY2027 (year ended 2027-03-31)"


def test_the_level_names_what_the_report_is_built_from():
    def summary(filename, annual_report_sources):
        from types import SimpleNamespace

        return {"financials": SimpleNamespace(
            filename=filename, annual_report_sources=annual_report_sources
        )}

    assert report_service.report_level(summary(None, [])) == report_service.LEVEL_MARKET
    assert report_service.report_level(summary("a.xlsx", [])) == report_service.LEVEL_FILE
    assert report_service.report_level(summary(None, ["x"])) == report_service.LEVEL_ANNUAL_REPORT
    assert report_service.report_level(summary("a.xlsx", ["x"])) == report_service.LEVEL_BOTH


# 18. An LLM that fails stops the report: no half report is returned
def test_an_llm_error_stops_the_report(db_session, sample_market, monkeypatch):
    def failing(messages, tools=None, max_tokens=None):
        raise llm_client.LLMError()

    monkeypatch.setattr(llm_client, "generate", failing)
    user = create_test_user(db_session)

    with pytest.raises(llm_client.LLMError):
        report_service.build_report(db_session, user, "SAMPLE")


# ---------------------------------------------------------------------------
# The shareholding table
# ---------------------------------------------------------------------------

# Helper: one shareholding table as the summary holds it (test data)
def holding(period_end, page_number, rows):
    from app.services.shareholding_service import HoldingRow, HoldingTable

    table = HoldingTable(period_end=period_end, rows=[], page_number=page_number, document_id=7)
    for category, quote, shares in rows:
        table.rows.append(HoldingRow(category=category, percent=Decimal(quote), quote=quote, shares=shares))
    return table


NEWEST_HOLDING = [("Promoters", "50.00", 500), ("Mutual Funds", "30.00", 300), ("Individuals", "20.00", 200)]


# 23. No table was read: the report has no shareholding table
def test_no_shareholding_table_without_a_read_table():
    assert report_service.shareholding_table({"shareholding": []}) is None
    # a summary built before this part existed has no such key at all
    assert report_service.shareholding_table({}) is None


# 24. One date: the names as printed, the percentages as printed, and the page in the note
def test_the_shareholding_table_of_one_date():
    table = report_service.shareholding_table({"shareholding": [holding(FY26, 86, NEWEST_HOLDING)]})

    assert table.title == "Shareholding pattern"
    assert table.columns == ["Category", "% of shares on 2026-03-31"]
    assert table.rows == [["Promoters", "50.00%"], ["Mutual Funds", "30.00%"], ["Individuals", "20.00%"]]
    assert "page 86 for 2026-03-31" in table.note
    assert "as the report prints them" in table.note
    assert "hold 1,000 shares in all" in table.note
    assert "n/a" not in table.note


# 25. A table without share counts says nothing about the number of shares
def test_the_note_of_a_table_without_share_counts():
    rows = [(name, quote, None) for name, quote, _ in NEWEST_HOLDING]
    table = report_service.shareholding_table({"shareholding": [holding(FY26, 178, rows)]})

    assert "shares in all" not in table.note
    assert table.rows[0] == ["Promoters", "50.00%"]


# 26. Two dates: the older one first, the rows matched by their printed name. A name
#     that only one of the two reports prints gets "n/a" for the other date.
def test_the_shareholding_table_of_two_dates():
    older = [("Promoters", "51.00", None), ("mutual  funds", "28.50", None), ("Banks", "20.50", None)]
    summary = {"shareholding": [holding(FY26, 86, NEWEST_HOLDING), holding(FY25, 85, older)]}

    table = report_service.shareholding_table(summary)

    assert table.columns == ["Category", "% of shares on 2025-03-31", "% of shares on 2026-03-31"]
    assert table.rows == [
        ["Promoters", "51.00%", "50.00%"],
        # the same name with another spelling of spaces and capitals is one row
        ["Mutual Funds", "28.50%", "30.00%"],
        ["Individuals", "n/a", "20.00%"],
        ["Banks", "20.50%", "n/a"],
    ]
    assert "page 85 for 2025-03-31 and page 86 for 2026-03-31" in table.note
    assert "n/a: the report of that date prints no row with this name" in table.note


# 27. Only the two newest dates are shown
def test_only_the_two_newest_dates_are_shown():
    summary = {"shareholding": [
        holding(FY26, 86, NEWEST_HOLDING), holding(FY25, 85, NEWEST_HOLDING), holding(FY24, 84, NEWEST_HOLDING),
    ]}

    table = report_service.shareholding_table(summary)

    assert table.columns == ["Category", "% of shares on 2025-03-31", "% of shares on 2026-03-31"]
    assert "2024" not in table.note


# 28. A report of a company with a saved table: the table stands in the summary section,
#     the level names the annual report, and the names of the categories never go to the LLM
def test_the_report_shows_the_shareholding_table(db_session, sample_market, scripted_llm):
    from app.repositories import company_repository, document_repository, shareholding_repository
    from app.services.shareholding_service import HoldingRow

    user = create_test_user(db_session)
    company_service.get_company(db_session, "SAMPLE")
    company = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    document = document_repository.create_document(
        db_session, user.organization_id, user.id, "annual-report.pdf", "hash-of-the-report", 1000
    )
    rows = [HoldingRow(category, Decimal(quote), quote, shares) for category, quote, shares in NEWEST_HOLDING]
    shareholding_repository.save_table(
        db_session, user.organization_id, company.id, document.id, user.id,
        period_end=FY26, page_number=86, rows=rows,
    )
    db_session.commit()
    scripted_llm["answers"] = list(FOUR_PLAIN)

    report = report_service.build_report(db_session, user, "SAMPLE")

    tables = section_of(report, "summary").tables
    assert [table.title for table in tables] == ["Key data", "Shareholding pattern"]
    assert tables[1].rows[1] == ["Mutual Funds", "30.00%"]
    assert report.level == report_service.LEVEL_ANNUAL_REPORT
    # the table changes no number of the report, so the note about two bases is not there
    assert report_service.TWO_BASES_NOTE not in report.notes

    # nothing of the table was shown to the LLM
    sent = " ".join(str(message) for call in scripted_llm["calls"] for message in call)
    assert "Mutual Funds" not in sent
    assert "Shareholding" not in sent


# 29. The level of a report with a shareholding table only, and with a file too
def test_the_level_counts_the_shareholding_table():
    from types import SimpleNamespace

    def summary(filename, shareholding):
        return {
            "financials": SimpleNamespace(filename=filename, annual_report_sources=[]),
            "shareholding": shareholding,
        }

    table = [holding(FY26, 86, NEWEST_HOLDING)]
    assert report_service.report_level(summary(None, table)) == report_service.LEVEL_ANNUAL_REPORT
    assert report_service.report_level(summary("a.xlsx", table)) == report_service.LEVEL_BOTH
    assert report_service.report_level(summary(None, [])) == report_service.LEVEL_MARKET
    # the yearly numbers do not come from a file because of the table
    assert report_service.numbers_from_files(summary(None, table)) is False
    assert report_service.numbers_from_files(summary("a.xlsx", [])) is True
