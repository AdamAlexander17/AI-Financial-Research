# Tests for the report routes and the background job that builds a report.
# Sample data only: the market data and the LLM are fakes, and the job uses the
# test database. Nothing goes out and nothing costs money.

# 1. Imports
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.integrations import llm_client, market_data_client
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.models.report import (
    STATUS_DELETED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    SavedReport,
)
from app.models.user import User
from app.repositories import report_repository
from app.services import company_service, document_service, report_service
from app.services.report_overview_service import NO_DOCUMENT
from app.services.web_search_service import start_of_today
from tests.conftest import TestSessionLocal
from tests.test_chat import login_as
from tests.test_report_graph import scripted_llm
from tests.test_report_service import CITED, FOUR_PLAIN, NO_WEB_SEARCH, PLAIN, sample_market


# 2. The background job must use the test database, never the real one
@pytest.fixture
def report_job(monkeypatch):
    monkeypatch.setattr(report_service, "open_session", TestSessionLocal)


#    Helper: ask for a report. The test client runs the background job before
#    it gives the answer back, so afterwards the report is already built.
def ask(client, headers, ticker="SAMPLE"):
    return client.post(f"/companies/{ticker}/reports", headers=headers)


def saved_reports() -> list[SavedReport]:
    db = TestSessionLocal()
    try:
        return list(db.query(SavedReport).order_by(SavedReport.id).all())
    finally:
        db.close()


# 3. Login is required everywhere
def test_reports_require_login(client, sample_market, report_job):
    assert client.post("/companies/SAMPLE/reports").status_code == 401
    assert client.get("/reports").status_code == 401
    assert client.get("/reports/1").status_code == 401
    assert client.delete("/reports/1").status_code == 401
    assert saved_reports() == []


# 4. The whole way: ask, the job builds it, read it
def test_a_report_is_accepted_built_and_read(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = [CITED, PLAIN, PLAIN, PLAIN]

    response = ask(client, headers, "sample")

    # the answer is the waiting report, without content
    assert response.status_code == 202
    accepted = response.json()
    assert accepted["ticker"] == "SAMPLE"
    assert accepted["status"] == STATUS_PENDING
    assert accepted["content"] is None
    assert accepted["finished_at"] is None

    # the job has run: the report is done
    body = client.get(f"/reports/{accepted['id']}", headers=headers).json()
    assert body["status"] == STATUS_DONE
    assert body["error"] is None
    assert body["finished_at"] is not None
    content = body["content"]
    assert content["ticker"] == "SAMPLE"
    assert content["company_name"] == "SAMPLE Company (test data)"
    assert content["level"] == report_service.LEVEL_MARKET
    assert [section["key"] for section in content["sections"]] == [
        "summary", "financials", "peers", "estimates",
    ]
    financials = content["sections"][1]
    assert financials["text"] == "The company is named in the key data [1]."
    assert financials["tables"][0]["title"] == "Financial performance by year"
    assert financials["tables"][0]["rows"][0][0] == "Revenue"
    assert content["footnotes"][0]["number"] == 1
    # no annual report is linked to the company, so the business overview is missing;
    # no test may search the web, so the industry section is missing too
    assert content["missing"] == [NO_DOCUMENT, NO_WEB_SEARCH]
    assert len(content["disclosures"]) == 6
    assert content["rewrites"] == 0
    # one LLM call per section, no more
    assert len(scripted_llm["calls"]) == 4


# 5. What stops a report before anything is saved
def test_an_unknown_company_is_not_found(client, sample_market, report_job, monkeypatch):
    def not_found(ticker):
        raise CompanyNotFoundError("Company not found: NOPE")

    monkeypatch.setattr(market_data_client, "get_company_profile", not_found)
    headers = login_as(client, "a@example.com")

    response = ask(client, headers, "NOPE")

    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"
    assert saved_reports() == []


def test_market_data_that_is_down_is_said_at_once(client, sample_market, report_job, monkeypatch):
    def down(ticker):
        raise MarketDataError("down (test data)")

    monkeypatch.setattr(market_data_client, "get_company_profile", down)
    headers = login_as(client, "a@example.com")

    response = ask(client, headers)

    assert response.status_code == 502
    assert saved_reports() == []


def test_a_used_up_budget_is_said_at_once(client, sample_market, report_job, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))
    headers = login_as(client, "a@example.com")

    response = ask(client, headers)

    assert response.status_code == 429
    assert response.json()["detail"] == "LLM budget limit reached"
    assert saved_reports() == []


# 6. A second click does not start a second report
def test_a_report_that_is_on_its_way_is_given_back(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    # a report of this company that is still waiting (as if its job had not run yet)
    db = TestSessionLocal()
    user = db.query(User).one()
    company = company_service.get_company(db, "SAMPLE")
    waiting = report_repository.create_report(
        db, user.organization_id, company.id, user.id, "SAMPLE"
    )
    db.commit()
    waiting_id = waiting.id
    db.close()

    response = ask(client, headers)

    # 200, the same report, and no job: the fake LLM has no answers and was not asked
    assert response.status_code == 200
    assert response.json()["id"] == waiting_id
    assert len(saved_reports()) == 1
    assert scripted_llm["calls"] == []


def test_a_finished_report_does_not_block_a_new_one(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN) * 2

    first = ask(client, headers)
    second = ask(client, headers)

    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["id"] != second.json()["id"]


# 7. The job never leaves a report "running", and never shows the raw error
def test_an_llm_error_ends_as_failed_with_a_reason(client, sample_market, report_job, monkeypatch):
    def failing(messages, tools=None, max_tokens=None):
        raise llm_client.LLMError()

    monkeypatch.setattr(llm_client, "generate", failing)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))
    headers = login_as(client, "a@example.com")

    accepted = ask(client, headers)

    assert accepted.status_code == 202
    body = client.get(f"/reports/{accepted.json()['id']}", headers=headers).json()
    assert body["status"] == STATUS_FAILED
    assert body["error"] == "The AI service is not available. Please try again later."
    assert body["content"] is None
    assert body["finished_at"] is not None


def test_market_data_failing_inside_the_job_ends_as_failed(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    headers = login_as(client, "a@example.com")

    def failing_summary(db, ticker, organization_id=None):
        raise MarketDataError("down (test data)")

    monkeypatch.setattr(company_service, "get_company_summary", failing_summary)

    accepted = ask(client, headers)

    body = client.get(f"/reports/{accepted.json()['id']}", headers=headers).json()
    assert body["status"] == STATUS_FAILED
    assert body["error"] == "Market data is unavailable right now. Please try again later."


def test_an_unexpected_error_is_not_shown_to_the_user(
    client, sample_market, report_job, monkeypatch
):
    def broken(db, user, ticker):
        raise RuntimeError("secret detail: password=abc (test data)")

    monkeypatch.setattr(report_service, "build_report", broken)
    headers = login_as(client, "a@example.com")

    accepted = ask(client, headers)

    body = client.get(f"/reports/{accepted.json()['id']}", headers=headers).json()
    assert body["status"] == STATUS_FAILED
    assert body["error"] == "The report could not be built."
    assert "secret" not in str(body)


def test_a_budget_that_runs_out_during_the_job_ends_as_failed(
    client, sample_market, report_job, monkeypatch
):
    from app.services.usage_service import BudgetExceededError

    def out_of_budget(db, user, ticker):
        raise BudgetExceededError()

    monkeypatch.setattr(report_service, "build_report", out_of_budget)
    headers = login_as(client, "a@example.com")

    accepted = ask(client, headers)

    body = client.get(f"/reports/{accepted.json()['id']}", headers=headers).json()
    assert body["status"] == STATUS_FAILED
    assert body["error"] == "The AI budget is used up, so the report could not be written."


def test_the_job_does_nothing_for_a_report_that_is_gone(report_job, db_session):
    # no report 999: the job ends quietly
    report_service.run_report(999)
    assert saved_reports() == []


# 8. The isolation rule
def test_another_organization_cannot_read_or_list_the_report(
    client, sample_market, report_job, scripted_llm
):
    owner = login_as(client, "a@example.com")
    outsider = login_as(client, "b@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, owner).json()["id"]

    assert client.get(f"/reports/{report_id}", headers=owner).status_code == 200
    foreign = client.get(f"/reports/{report_id}", headers=outsider)
    assert foreign.status_code == 404
    assert foreign.json()["detail"] == "Report not found"
    assert [row["id"] for row in client.get("/reports", headers=owner).json()] == [report_id]
    assert client.get("/reports", headers=outsider).json() == []


def test_a_report_that_does_not_exist_is_not_found(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    assert client.get("/reports/999", headers=headers).status_code == 404


# 9. The list: newest first, and without the content
def test_the_list_is_newest_first_and_has_no_content(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN) * 2
    first = ask(client, headers).json()["id"]
    second = ask(client, headers, "OTHER").json()["id"]

    rows = client.get("/reports", headers=headers).json()

    assert [row["id"] for row in rows] == [second, first]
    assert [row["ticker"] for row in rows] == ["OTHER", "SAMPLE"]
    assert [row["status"] for row in rows] == [STATUS_DONE, STATUS_DONE]
    assert "content" not in rows[0]


# 10. Reports that were waiting or running when the server stopped
def test_interrupted_reports_are_marked_failed(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    done_id = ask(client, headers).json()["id"]

    db = TestSessionLocal()
    user = db.query(User).one()
    company = company_service.get_company(db, "SAMPLE")
    waiting = report_repository.create_report(db, user.organization_id, company.id, user.id, "SAMPLE")
    running = report_repository.create_report(db, user.organization_id, company.id, user.id, "SAMPLE")
    report_repository.mark_running(db, running)
    db.commit()
    waiting_id, running_id = waiting.id, running.id
    db.close()

    assert report_service.fail_interrupted_reports() == 2
    # a second start of the server finds nothing more
    assert report_service.fail_interrupted_reports() == 0

    by_id = {report.id: report for report in saved_reports()}
    assert by_id[done_id].status == STATUS_DONE
    for report_id in (waiting_id, running_id):
        assert by_id[report_id].status == STATUS_FAILED
        assert by_id[report_id].error.startswith("The server stopped while the report")
    # and the user can ask again: nothing blocks a new report now
    scripted_llm["answers"] = list(FOUR_PLAIN)
    assert ask(client, headers).status_code == 202


# 11. What is saved can be read back as a report
def test_a_report_turned_into_data_keeps_everything(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]

    saved = saved_reports()[0]

    assert saved.id == report_id
    assert sorted(saved.content.keys()) == [
        "company_name", "disclosures", "footnotes", "generated_at", "level", "missing",
        "notes", "rewrites", "sections", "ticker",
    ]
    # the time is saved as text with its time zone
    assert saved.content["generated_at"].endswith("+00:00")


# 12. The check really runs when the server starts
def test_the_server_start_marks_interrupted_reports(client, sample_market, report_job, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    # the check for documents runs at start too: it must use the test database as well
    monkeypatch.setattr(document_service, "open_session", TestSessionLocal)
    login_as(client, "a@example.com")
    db = TestSessionLocal()
    user = db.query(User).one()
    company = company_service.get_company(db, "SAMPLE")
    report_repository.create_report(db, user.organization_id, company.id, user.id, "SAMPLE")
    db.commit()
    db.close()

    # "with" starts the app the way the server does, and stops it again
    with TestClient(app):
        pass

    assert [report.status for report in saved_reports()] == [STATUS_FAILED]


# 13. Delete a report
#     Helper: a report that was put into the table by hand, without a job (test data)
def waiting_report(email: str = "a@example.com") -> int:
    db = TestSessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        company = company_service.get_company(db, "SAMPLE")
        report = report_repository.create_report(
            db, user.organization_id, company.id, user.id, "SAMPLE"
        )
        db.commit()
        return report.id
    finally:
        db.close()


def test_a_deleted_report_is_gone_for_the_user(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]

    response = client.delete(f"/reports/{report_id}", headers=headers)

    assert response.status_code == 204
    assert client.get(f"/reports/{report_id}", headers=headers).status_code == 404
    assert client.get("/reports", headers=headers).json() == []
    # the row stays, without the text of the report
    saved = saved_reports()[0]
    assert saved.id == report_id
    assert saved.status == STATUS_DELETED
    assert saved.content is None
    # a second delete finds nothing
    again = client.delete(f"/reports/{report_id}", headers=headers)
    assert again.status_code == 404
    assert again.json()["detail"] == "Report not found"


def test_a_failed_report_can_be_deleted_and_loses_its_reason(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    report_id = waiting_report()
    with TestSessionLocal() as db:
        report = report_repository.get_report_for_job(db, report_id)
        report_repository.mark_failed(db, report, "The report could not be built.")
        db.commit()

    assert client.delete(f"/reports/{report_id}", headers=headers).status_code == 204

    saved = saved_reports()[0]
    assert saved.status == STATUS_DELETED
    assert saved.error is None


def test_a_report_that_does_not_exist_cannot_be_deleted(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    assert client.delete("/reports/999", headers=headers).status_code == 404


def test_another_organization_cannot_delete_the_report(
    client, sample_market, report_job, scripted_llm
):
    owner = login_as(client, "a@example.com")
    outsider = login_as(client, "b@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, owner).json()["id"]

    response = client.delete(f"/reports/{report_id}", headers=outsider)

    # "not found", as if it did not exist, and the report is still there
    assert response.status_code == 404
    assert response.json()["detail"] == "Report not found"
    assert client.get(f"/reports/{report_id}", headers=owner).json()["status"] == STATUS_DONE


def test_delete_only_by_the_one_who_asked_or_an_admin(
    client, sample_market, report_job, scripted_llm
):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]

    # the user becomes a plain member, and the report was asked for by someone else
    with TestSessionLocal() as db:
        login_as(client, "b@example.com")
        other_user = db.scalar(select(User).where(User.email == "b@example.com"))
        db.execute(update(User).where(User.email == "a@example.com").values(role="member"))
        db.execute(update(SavedReport).values(created_by=other_user.id))
        db.commit()
    response = client.delete(f"/reports/{report_id}", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only the person who asked for the report or an admin can delete it"
    )
    assert client.get(f"/reports/{report_id}", headers=headers).json()["status"] == STATUS_DONE

    # as an admin the same user may delete it
    with TestSessionLocal() as db:
        db.execute(update(User).where(User.email == "a@example.com").values(role="admin"))
        db.commit()
    assert client.delete(f"/reports/{report_id}", headers=headers).status_code == 204


def test_a_plain_member_can_delete_the_own_report(client, sample_market, report_job, scripted_llm):
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]
    with TestSessionLocal() as db:
        db.execute(update(User).where(User.email == "a@example.com").values(role="member"))
        db.commit()

    assert client.delete(f"/reports/{report_id}", headers=headers).status_code == 204


def test_a_report_that_is_being_built_cannot_be_deleted(client, sample_market, report_job):
    headers = login_as(client, "a@example.com")
    waiting_id = waiting_report()
    running_id = waiting_report()
    with TestSessionLocal() as db:
        report_repository.mark_running(db, report_repository.get_report_for_job(db, running_id))
        db.commit()

    for report_id in (waiting_id, running_id):
        response = client.delete(f"/reports/{report_id}", headers=headers)
        assert response.status_code == 409
        assert response.json()["detail"] == (
            "The report is still being built. Please try again in a few minutes."
        )
    assert [report.status for report in saved_reports()] == [STATUS_PENDING, STATUS_RUNNING]


# 14. The daily limit of one organization
def test_the_daily_limit_stops_a_new_report(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    monkeypatch.setattr(settings, "report_daily_limit", 2)
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN) * 2
    assert ask(client, headers).status_code == 202
    assert ask(client, headers, "OTHER").status_code == 202

    response = ask(client, headers)

    assert response.status_code == 429
    assert response.json()["detail"] == "The daily report limit is used up"
    # nothing was saved for the third one, and the LLM wrote two reports only
    assert len(saved_reports()) == 2
    assert len(scripted_llm["calls"]) == 8


def test_a_deleted_report_still_counts_for_the_day(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    monkeypatch.setattr(settings, "report_daily_limit", 1)
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN)
    report_id = ask(client, headers).json()["id"]
    assert client.delete(f"/reports/{report_id}", headers=headers).status_code == 204

    # deleting a report does not give the organization a new one
    assert ask(client, headers).status_code == 429


def test_the_limit_of_one_organization_does_not_stop_another(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    monkeypatch.setattr(settings, "report_daily_limit", 1)
    first = login_as(client, "a@example.com")
    second = login_as(client, "b@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN) * 2

    assert ask(client, first).status_code == 202
    assert ask(client, first).status_code == 429
    assert ask(client, second).status_code == 202


def test_only_the_reports_of_today_count(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    monkeypatch.setattr(settings, "report_daily_limit", 1)
    headers = login_as(client, "a@example.com")
    scripted_llm["answers"] = list(FOUR_PLAIN) * 2
    assert ask(client, headers).status_code == 202

    # as if that report had been asked for at the first moment of today: it counts
    with TestSessionLocal() as db:
        db.execute(update(SavedReport).values(created_at=start_of_today()))
        db.commit()
    assert ask(client, headers).status_code == 429

    # one second earlier it was yesterday: the organization has its report of today left
    with TestSessionLocal() as db:
        db.execute(update(SavedReport).values(created_at=start_of_today() - timedelta(seconds=1)))
        db.commit()
    assert ask(client, headers).status_code == 202


def test_a_report_on_its_way_is_given_back_when_the_limit_is_used_up(
    client, sample_market, report_job, scripted_llm, monkeypatch
):
    monkeypatch.setattr(settings, "report_daily_limit", 1)
    headers = login_as(client, "a@example.com")
    waiting_id = waiting_report()

    response = ask(client, headers)

    # a second click is no new report, so the limit does not refuse it
    assert response.status_code == 200
    assert response.json()["id"] == waiting_id
    assert scripted_llm["calls"] == []
