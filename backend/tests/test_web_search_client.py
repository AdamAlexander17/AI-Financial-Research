# Tests for the web search client. Sample data only: the HTTP call is replaced, no network.
import httpx
import pytest

from app.core.config import settings
from app.integrations import web_search_client
from app.integrations.web_search_client import WebSearchError


# 1. A FAKE HTTP answer (tests only)
class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body

    def json(self):
        return self.body


# 2. FAKE search service fixture: saves every request, returns the answer set in "response"
@pytest.fixture
def fake_tavily(monkeypatch):
    state = {
        "calls": [],
        "response": FakeResponse(200, {"results": [
            {
                "title": "Sample news (test data)",
                "url": "https://example.com/news",
                "content": "x" * 900,
                "published_date": "Mon, 21 Dec 2026 10:00:00 GMT",
            },
            {"title": "No link (test data)", "content": "skipped"},
        ]}),
    }

    def fake_post(url, headers=None, json=None, timeout=None):
        state["calls"].append({"url": url, "headers": headers, "json": json})
        if state["response"] is None:
            raise httpx.ConnectError("no network (test data)")
        return state["response"]

    monkeypatch.setattr(web_search_client.httpx, "post", fake_post)
    monkeypatch.setattr(settings, "tavily_api_key", "test-key")
    return state


# 3. Results come back with the link, the date and shortened text
def test_search_web(fake_tavily):
    results = web_search_client.search_web("  sample company news  ", topic="news")

    assert len(results) == 1
    assert results[0].url == "https://example.com/news"
    assert results[0].published_date == "Mon, 21 Dec 2026 10:00:00 GMT"
    assert len(results[0].content) == 500

    sent = fake_tavily["calls"][0]
    assert sent["json"]["query"] == "sample company news"
    assert sent["json"]["topic"] == "news"
    assert sent["json"]["search_depth"] == "basic"
    assert sent["headers"]["Authorization"] == "Bearer test-key"


# 4. Bad input never reaches the search service
def test_bad_input_is_not_sent(fake_tavily):
    for query, topic in [("", "general"), ("x" * 201, "general"), ("ok", "sports")]:
        with pytest.raises(WebSearchError):
            web_search_client.search_web(query, topic=topic)

    assert fake_tavily["calls"] == []


# 5. No key in .env: a clear error and no request
def test_no_key(fake_tavily, monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "")

    with pytest.raises(WebSearchError, match="not configured"):
        web_search_client.search_web("sample")

    assert fake_tavily["calls"] == []


# 6. The service answers with an error (432 = monthly limit used up)
def test_service_error(fake_tavily):
    fake_tavily["response"] = FakeResponse(432, {"detail": {"error": "limit"}})

    with pytest.raises(WebSearchError, match="432"):
        web_search_client.search_web("sample")


# 7. No network
def test_no_network(fake_tavily):
    fake_tavily["response"] = None

    with pytest.raises(WebSearchError, match="Could not reach"):
        web_search_client.search_web("sample")