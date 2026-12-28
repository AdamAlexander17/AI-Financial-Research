# Tests for report_repository: saving a report, its states, and the isolation rule.
# Sample data only.

# 1. Imports
from datetime import datetime, timezone

from app.integrations.market_data_client import CompanyProfile
from app.models.report import STATUS_DONE, STATUS_FAILED, STATUS_PENDING, STATUS_RUNNING
from app.repositories import (
    company_repository,
    organization_repository,
    report_repository,
    user_repository,
)
from tests.test_usage import create_test_user


# 2. One company row (test data)
def make_company(db, ticker: str = "SAMPLE"):
    profile = CompanyProfile(
        ticker=ticker,
        name="Sample Company (test data)",
        exchange="TEST",
        currency="INR",
        sector=None,
        industry=None,
        price=None,
        price_time=None,
        shares_outstanding=None,
        week52_high=None,
        week52_low=None,
        source="Test data",
        fetched_at=datetime.now(timezone.utc),
    )
    company = company_repository.save_company(db, profile)
    db.commit()
    return company


#    A user of a second organization (test data)
def make_outsider(db):
    organization = organization_repository.create_organization(db, "Other Company")
    user = user_repository.create_user(
        db,
        organization_id=organization.id,
        email="outsider@example.com",
        hashed_password="not-a-real-hash",
        full_name="Outsider",
        role="admin",
    )
    db.commit()
    return user


def new_report(db, user, company):
    report = report_repository.create_report(
        db, user.organization_id, company.id, user.id, company.ticker
    )
    db.commit()
    return report


# 3. A new report waits, and has nothing in it yet
def test_a_new_report_is_pending_and_empty(db_session):
    user = create_test_user(db_session)
    company = make_company(db_session)

    report = new_report(db_session, user, company)

    assert report.id is not None
    assert report.status == STATUS_PENDING
    assert report.ticker == "SAMPLE"
    assert report.organization_id == user.organization_id
    assert report.created_by == user.id
    assert report.content is None
    assert report.error is None
    assert report.created_at is not None
    assert report.finished_at is None


# 4. The states
def test_a_report_goes_from_running_to_done(db_session):
    user = create_test_user(db_session)
    report = new_report(db_session, user, make_company(db_session))

    report_repository.mark_running(db_session, report)
    db_session.commit()
    assert report.status == STATUS_RUNNING
    assert report.finished_at is None

    content = {"ticker": "SAMPLE", "sections": [{"key": "summary", "text": "Sample text."}]}
    report_repository.mark_done(db_session, report, content)
    db_session.commit()

    saved = report_repository.get_report(db_session, user.organization_id, report.id)
    assert saved.status == STATUS_DONE
    assert saved.content == content
    assert saved.error is None
    assert saved.finished_at is not None


def test_a_failed_report_keeps_the_reason_and_no_content(db_session):
    user = create_test_user(db_session)
    report = new_report(db_session, user, make_company(db_session))

    report_repository.mark_failed(db_session, report, "The market data is unavailable.")
    db_session.commit()

    saved = report_repository.get_report(db_session, user.organization_id, report.id)
    assert saved.status == STATUS_FAILED
    assert saved.error == "The market data is unavailable."
    assert saved.content is None
    assert saved.finished_at is not None


def test_a_long_reason_is_cut_to_the_size_of_the_column(db_session):
    user = create_test_user(db_session)
    report = new_report(db_session, user, make_company(db_session))

    report_repository.mark_failed(db_session, report, "x" * 1000)
    db_session.commit()

    assert len(report.error) == 300


# 5. The isolation rule
def test_another_organization_cannot_get_the_report(db_session):
    owner = create_test_user(db_session)
    outsider = make_outsider(db_session)
    report = new_report(db_session, owner, make_company(db_session))

    assert report_repository.get_report(db_session, owner.organization_id, report.id) is not None
    assert report_repository.get_report(db_session, outsider.organization_id, report.id) is None


def test_a_report_that_does_not_exist_is_none(db_session):
    user = create_test_user(db_session)
    assert report_repository.get_report(db_session, user.organization_id, 999) is None


def test_the_list_holds_only_the_reports_of_the_own_organization(db_session):
    owner = create_test_user(db_session)
    outsider = make_outsider(db_session)
    company = make_company(db_session)
    first = new_report(db_session, owner, company)
    second = new_report(db_session, owner, company)
    foreign = new_report(db_session, outsider, company)

    own = report_repository.list_reports(db_session, owner.organization_id)
    other = report_repository.list_reports(db_session, outsider.organization_id)

    # newest first
    assert [report.id for report in own] == [second.id, first.id]
    assert [report.id for report in other] == [foreign.id]


def test_the_list_is_never_longer_than_the_limit(db_session, monkeypatch):
    monkeypatch.setattr(report_repository, "MAX_LISTED_REPORTS", 2)
    user = create_test_user(db_session)
    company = make_company(db_session)
    for count in range(3):
        new_report(db_session, user, company)

    assert len(report_repository.list_reports(db_session, user.organization_id)) == 2
