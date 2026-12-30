# Tests for the web search limits. Sample data only: the search service is replaced, no network.
from datetime import timedelta

import pytest

from app.core.config import settings
from app.integrations import web_search_client
from app.integrations.web_search_client import WebResult, WebSearchError
from app.models.organization import Organization
from app.models.user import User
from app.models.web_search import WebSearch
from app.services import web_search_service
from app.services.web_search_service import WebSearchLimitError


# 1. FAKE search fixture (tests only): counts the calls, returns one sample result
@pytest.fixture
def fake_search_web(monkeypatch):
    state = {"calls": 0, "fail": False}

    def fake(query, topic="general"):
        state["calls"] += 1
        if state["fail"]:
            raise WebSearchError("Search failed (test data)")
        return [WebResult("Sample (test data)", "https://example.com", "text", None)]

    monkeypatch.setattr(web_search_client, "search_web", fake)
    return state


# 2. Helper: one user in a new organization
def make_user(db, email):
    organization = Organization(name="Sample Org (test data)")
    db.add(organization)
    db.flush()
    user = User(
        organization_id=organization.id,
        email=email,
        hashed_password="not-a-real-hash",
        full_name="Test User",
    )
    db.add(user)
    db.commit()
    return user


# 3. A search returns the results and is recorded
def test_search_is_recorded(db_session, fake_search_web):
    user = make_user(db_session, "a@example.com")

    results = web_search_service.search(db_session, user, "  sample news ", topic="news")

    assert results[0].url == "https://example.com"
    saved = db_session.query(WebSearch).one()
    assert saved.organization_id == user.organization_id
    assert saved.user_id == user.id
    assert saved.query == "sample news"
    assert saved.topic == "news"
    assert saved.result_count == 1


# 4. The daily limit stops one organization, not the others
def test_daily_limit(db_session, fake_search_web, monkeypatch):
    monkeypatch.setattr(settings, "web_search_daily_limit", 2)
    first = make_user(db_session, "a@example.com")
    second = make_user(db_session, "b@example.com")

    web_search_service.search(db_session, first, "one")
    web_search_service.search(db_session, first, "two")
    with pytest.raises(WebSearchLimitError, match="daily"):
        web_search_service.search(db_session, first, "three")

    web_search_service.search(db_session, second, "one")
    assert fake_search_web["calls"] == 3


# 5. Searches from yesterday do not count for today
def test_yesterday_does_not_count(db_session, fake_search_web, monkeypatch):
    monkeypatch.setattr(settings, "web_search_daily_limit", 1)
    user = make_user(db_session, "a@example.com")
    web_search_service.search(db_session, user, "one")

    row = db_session.query(WebSearch).one()
    row.created_at = web_search_service.start_of_today() - timedelta(minutes=1)
    db_session.commit()

    web_search_service.search(db_session, user, "two")
    assert fake_search_web["calls"] == 2


# 6. The monthly limit stops everybody
def test_monthly_limit(db_session, fake_search_web, monkeypatch):
    monkeypatch.setattr(settings, "web_search_monthly_limit", 1)
    first = make_user(db_session, "a@example.com")
    second = make_user(db_session, "b@example.com")

    web_search_service.search(db_session, first, "one")
    with pytest.raises(WebSearchLimitError, match="monthly"):
        web_search_service.search(db_session, second, "two")

    assert fake_search_web["calls"] == 1


# 7. A failed search is not recorded, so it does not use up the limit
def test_failed_search_is_not_recorded(db_session, fake_search_web):
    user = make_user(db_session, "a@example.com")
    fake_search_web["fail"] = True

    with pytest.raises(WebSearchError):
        web_search_service.search(db_session, user, "one")

    assert db_session.query(WebSearch).count() == 0


# 8. The site list, the time range and the length of the text are passed on only when
#    they are given. The chat tool gives none: its search stays as it was.
def test_the_options_of_a_search_are_passed_on(db_session, monkeypatch):
    calls = []

    def fake(query, topic="general", **options):
        calls.append((query, topic, options))
        return [WebResult("Sample (test data)", "https://example.com", "text", None)]

    monkeypatch.setattr(web_search_client, "search_web", fake)
    user = make_user(db_session, "a@example.com")

    web_search_service.search(db_session, user, "one")
    web_search_service.search(
        db_session, user, "two", "general",
        domains=["example.com"], time_range="year", max_chars=2000,
    )

    assert calls == [
        ("one", "general", {}),
        ("two", "general", {"domains": ["example.com"], "time_range": "year", "max_chars": 2000}),
    ]
    # both are recorded: a search of a report counts like a search of the chat
    assert db_session.query(WebSearch).count() == 2
