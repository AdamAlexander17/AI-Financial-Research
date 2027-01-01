# Tests for the route that gives a finished report as a PDF file, and for the charts
# that are saved with a report.
# Sample data only: the market data and the LLM are fakes, and the job uses the
# test database. Nothing goes out and nothing costs money.

# 1. Imports
import copy
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader
from sqlalchemy import select, update

from app.integrations import llm_client, market_data_client
from app.models.report import STATUS_DONE, STATUS_RUNNING, SavedReport
from app.models.user import User
from app.repositories import report_repository
from tests.conftest import TestSessionLocal
from tests.test_chat import login_as
from tests.test_report_graph import scripted_llm
from tests.test_report_service import CITED, FOUR_PLAIN, PLAIN, sample_market
from tests.test_reports import ask, report_job, saved_reports, waiting_report


# 2. Helpers
#    Ask for a report and give back its id. The test client runs the background
#    job before it answers, so the report is already built.
def built_report(client, headers, scripted_llm) -> int:
    scripted_llm["answers"] = list(FOUR_PLAIN)
    return ask(client, headers).json()["id"]


def get_pdf(client, report_id, headers=None):
    return client.get(f"/reports/{report_id}/pdf", headers=headers)


#    All words of a PDF, page after page
def words_of(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    return "\n".join(page.extract_text() for page in reader.pages)


def count_pictures(data: bytes) -> int:
    reader = PdfReader(BytesIO(data))
    return sum(len(page.images) for page in reader.pages)


#    Change the saved content of a report by hand (test data)
def save_content(report_id: int, content) -> None:
    with TestSessionLocal() as db:
        db.execute(update(SavedReport).where(SavedReport.id == report_id).values(content=content))
        db.commit()


# 3. Login is required
def test_the_pdf_requires_login(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)

    without_login = get_pdf(client, report_id)
    wrong_login = get_pdf(client, report_id, {"Authorization": "Bearer not-a-token"})

    assert without_login.status_code == 401
    assert wrong_login.status_code == 401
    assert b"%PDF" not in without_login.content
    assert b"%PDF" not in wrong_login.content


# 4. The whole way: ask, the job builds the report, get it as a PDF file
def test_a_finished_report_is_given_as_a_pdf(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = [CITED, PLAIN, PLAIN, PLAIN]
    report_id = ask(client, headers).json()["id"]
    content = client.get(f"/reports/{report_id}", headers=headers).json()["content"]

    response = get_pdf(client, report_id, headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    # the browser saves the file under a name with the ticker and the day of the report
    day = content["generated_at"][:10]
    assert response.headers["content-disposition"] == (
        f'attachment; filename="report-SAMPLE-{day}.pdf"'
    )
    # a report belongs to one organization: no shared cache may keep a copy
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content[:5] == b"%PDF-"

    # the PDF shows what the report shows
    text = words_of(response.content)
    assert "SAMPLE Company (test data)" in text
    assert "SAMPLE · Research report" in text
    assert "Built from: Market data only" in text
    for section in content["sections"]:
        assert section["title"] in text
    assert "The company is named in the key data [1]." in text
    assert "Financial performance by year" in text
    assert "Sources" in text
    assert "Disclosures" in text
    for line in content["disclosures"]:
        # a long line is broken over several lines in the PDF: its first words are enough
        assert line[:40] in text
    # one picture for every chart of the report
    charts = [chart for section in content["sections"] for chart in section["charts"]]
    assert len(charts) == 3
    assert count_pictures(response.content) == 3


# 5. The PDF is laid out from the saved report: no LLM is asked and nothing is fetched
def test_the_pdf_asks_no_llm_and_fetches_nothing(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)
    assert len(scripted_llm["calls"]) == 4
    before = copy.deepcopy(saved_reports()[0].content)

    # from here on, every call to the LLM or to the market data is an error
    def not_allowed(*args, **kwargs):
        raise AssertionError("The PDF must not ask the LLM or the market data")

    monkeypatch.setattr(llm_client, "generate", not_allowed)
    monkeypatch.setattr(market_data_client, "get_company_profile", not_allowed)
    monkeypatch.setattr(market_data_client, "get_financial_values", not_allowed)
    monkeypatch.setattr(market_data_client, "find_peers", not_allowed)

    first = get_pdf(client, report_id, headers)
    second = get_pdf(client, report_id, headers)

    assert first.status_code == 200
    assert second.status_code == 200
    # the same report gives the same words both times
    assert words_of(first.content) == words_of(second.content)
    # and the saved report is untouched
    saved = saved_reports()[0]
    assert saved.content == before
    assert saved.status == STATUS_DONE


# 6. The isolation rule
def test_another_organization_cannot_get_the_pdf(client, sample_market, report_job, scripted_llm):
    owner = login_as(client, "a@example.com")
    outsider = login_as(client, "b@example.com")
    report_id = built_report(client, owner, scripted_llm)

    foreign = get_pdf(client, report_id, outsider)

    # "not found", as if it did not exist
    assert foreign.status_code == 404
    assert foreign.json() == {"detail": "Report not found"}
    assert b"%PDF" not in foreign.content
    assert get_pdf(client, report_id, owner).status_code == 200


def test_a_colleague_of_the_same_organization_can_get_the_pdf(
    client, sample_market, report_job, scripted_llm
):
    owner = login_as(client, "a@example.com")
    colleague = login_as(client, "b@example.com")
    report_id = built_report(client, owner, scripted_llm)
    assert get_pdf(client, report_id, colleague).status_code == 404

    # the second user is moved into the organization of the first, as a plain member
    with TestSessionLocal() as db:
        first_user = db.scalar(select(User).where(User.email == "a@example.com"))
        db.execute(
            update(User)
            .where(User.email == "b@example.com")
            .values(organization_id=first_user.organization_id, role="member")
        )
        db.commit()

    response = get_pdf(client, report_id, colleague)

    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"


def test_a_report_that_does_not_exist_has_no_pdf(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")

    response = get_pdf(client, 999, headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Report not found"}


# 7. Only a finished report has a PDF
def test_a_waiting_report_has_no_pdf_yet(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    report_id = waiting_report()

    waiting = get_pdf(client, report_id, headers)
    with TestSessionLocal() as db:
        db.execute(update(SavedReport).values(status=STATUS_RUNNING))
        db.commit()
    running = get_pdf(client, report_id, headers)

    for response in [waiting, running]:
        assert response.status_code == 409
        assert response.json() == {"detail": "The report is not ready yet"}


def test_a_failed_report_has_no_pdf(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    report_id = waiting_report()
    with TestSessionLocal() as db:
        report = report_repository.get_report_for_job(db, report_id)
        report_repository.mark_failed(db, report, "The report could not be built.")
        db.commit()

    response = get_pdf(client, report_id, headers)

    assert response.status_code == 409
    assert response.json() == {"detail": "The report could not be built, so there is no PDF of it"}


def test_a_deleted_report_has_no_pdf(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)
    assert get_pdf(client, report_id, headers).status_code == 200

    assert client.delete(f"/reports/{report_id}", headers=headers).status_code == 204

    response = get_pdf(client, report_id, headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Report not found"}


def test_a_saved_report_in_a_wrong_shape_is_said_plainly(
    client, sample_market, report_job, scripted_llm
):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)
    save_content(report_id, {"ticker": "SAMPLE", "sections": "not a list (test data)"})

    response = get_pdf(client, report_id, headers)

    # no half PDF and no raw error: one plain sentence
    assert response.status_code == 409
    assert response.json() == {"detail": "The saved report cannot be shown as a PDF"}


# 8. The charts are saved with the report, and only the financial section has them
def test_a_built_report_holds_its_charts(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)

    content = client.get(f"/reports/{report_id}", headers=headers).json()["content"]

    charts = {section["key"]: section["charts"] for section in content["sections"]}
    assert charts["summary"] == []
    assert charts["peers"] == []
    assert charts["estimates"] == []
    financials = charts["financials"]
    # the sample company has three years of revenue and net income, and equity for
    # one year only: so no chart of returns (one point is not a chart)
    assert [chart["key"] for chart in financials] == ["revenue", "net_income", "margins"]
    # every chart says where its numbers come from: the same origin as the table's
    table_note = content["sections"][1]["tables"][0]["note"]
    assert table_note.startswith("Calculated by this app from: Test data. ")
    for chart in financials:
        assert chart["labels"] == ["FY2024", "FY2025", "FY2026"]
        assert chart["note"] == (
            "Calculated by this app from: Test data. "
            'The same numbers as in the table "Financial performance by year".'
        )

    revenue = financials[0]
    assert revenue["kind"] == "columns"
    assert revenue["unit"] == "INR crore"
    assert len(revenue["series"]) == 1
    assert revenue["series"][0]["name"] == "Revenue"
    assert revenue["series"][0]["slot"] == 0
    assert [Decimal(value) for value in revenue["series"][0]["values"]] == [
        Decimal("1000"), Decimal("1100"), Decimal("1210"),
    ]

    net_income = financials[1]
    assert [Decimal(value) for value in net_income["series"][0]["values"]] == [
        Decimal("50"), Decimal("110"), Decimal("121"),
    ]

    # no EBITDA in the sample data: that line is left out, and the net margin
    # keeps its own place (and so its own colour)
    margins = financials[2]
    assert margins["kind"] == "lines"
    assert margins["unit"] == "%"
    assert [(series["name"], series["slot"]) for series in margins["series"]] == [
        ("Net margin", 1),
    ]
    assert [Decimal(value) for value in margins["series"][0]["values"]] == [
        Decimal("5"), Decimal("10"), Decimal("10"),
    ]


#    The numbers of a chart are the numbers of the table above it
def test_the_charts_show_the_numbers_of_the_yearly_table(
    client, sample_market, report_job, scripted_llm
):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)
    content = client.get(f"/reports/{report_id}", headers=headers).json()["content"]
    financials = content["sections"][1]
    table = financials["tables"][0]
    assert table["title"] == "Financial performance by year"

    #  the table: one row per item, one cell per year ("1,210.00 crore", "10.00%")
    def numbers_of(row_name: str) -> list[Decimal]:
        for row in table["rows"]:
            if row[0] == row_name:
                cells = [text.replace(",", "").replace("%", "").split(" ")[0] for text in row[1:]]
                return [Decimal(text) for text in cells]
        raise AssertionError(f"No row {row_name} in the table")

    checked = 0
    for chart in financials["charts"]:
        # the years of the chart are the years of the table, in the same order
        assert [label[2:] for label in chart["labels"]] == [
            column[2:6] for column in table["columns"][1:]
        ]
        for series in chart["series"]:
            assert [Decimal(value) for value in series["values"]] == numbers_of(series["name"])
            checked += 1
    assert checked == 3


#    What is saved in the table is the same as what the route gives
def test_the_charts_are_saved_with_the_report(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)

    saved = saved_reports()[0].content
    shown = client.get(f"/reports/{report_id}", headers=headers).json()["content"]

    saved_charts = saved["sections"][1]["charts"]
    shown_charts = shown["sections"][1]["charts"]
    assert [chart["key"] for chart in saved_charts] == ["revenue", "net_income", "margins"]
    # the numbers are saved as text, exactly as the route shows them
    assert saved_charts[0]["series"][0]["values"] == ["1000.00", "1100.00", "1210.00"]
    assert shown_charts == saved_charts
    for section in saved["sections"]:
        assert "charts" in section


# 9. A report that was saved before charts existed is still read, and still printed
def test_an_old_report_without_charts_is_read_and_printed(
    client, sample_market, report_job, scripted_llm
):
    headers = login_as(client, "a@example.com")
    report_id = built_report(client, headers, scripted_llm)
    old = copy.deepcopy(saved_reports()[0].content)
    for section in old["sections"]:
        del section["charts"]
    save_content(report_id, old)

    shown = client.get(f"/reports/{report_id}", headers=headers)
    response = get_pdf(client, report_id, headers)

    assert shown.status_code == 200
    for section in shown.json()["content"]["sections"]:
        assert section["charts"] == []
    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"
    assert count_pictures(response.content) == 0
    text = words_of(response.content)
    assert "Financial performance by year" in text
    # no heading for charts that are not there
    assert "Charts" not in text


# 10. A company with two years still gets its charts; with one year it gets none,
#     and the report is built all the same
def test_two_years_give_charts(client, sample_market, report_job, scripted_llm):
    sample_market["years"] = 2
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]

    body = client.get(f"/reports/{report_id}", headers=headers).json()
    response = get_pdf(client, report_id, headers)

    assert body["status"] == STATUS_DONE
    charts = [
        chart for section in body["content"]["sections"] for chart in section["charts"]
    ]
    assert [chart["key"] for chart in charts] == ["revenue", "net_income", "margins"]
    assert charts[0]["labels"] == ["FY2025", "FY2026"]
    assert response.status_code == 200
    assert count_pictures(response.content) == 3
