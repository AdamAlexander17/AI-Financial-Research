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


# 8. A plain search asks for every site and every date
def test_a_plain_search_has_no_site_list_and_no_time_range(fake_tavily):
    web_search_client.search_web("sample")

    sent = fake_tavily["calls"][0]["json"]
    assert "include_domains" not in sent
    assert "time_range" not in sent
    assert sent["include_published_date"] is True


# 9. A search on a list of sites, of the last year, with more text of each page
#    (the industry section of a report asks this way)
def test_a_search_on_a_list_of_sites(fake_tavily):
    results = web_search_client.search_web(
        "sample industry", domains=["example.com", "example.org"], time_range="year",
        max_chars=700,
    )

    sent = fake_tavily["calls"][0]["json"]
    assert sent["include_domains"] == ["example.com", "example.org"]
    assert sent["time_range"] == "year"
    # still the search that costs one credit
    assert sent["search_depth"] == "basic"
    assert len(results[0].content) == 700


def test_an_unknown_time_range_is_not_sent(fake_tavily):
    with pytest.raises(WebSearchError, match="Unknown time range"):
        web_search_client.search_web("sample", time_range="decade")

    assert fake_tavily["calls"] == []


# 10. The published date of a result as a real date
def test_the_published_date_is_read():
    def result(date_text):
        return web_search_client.WebResult("Sample (test data)", "https://example.com", "x", date_text)

    read = web_search_client.read_published_date
    published = read(result("Mon, 21 Dec 2026 10:00:00 GMT"))
    assert (published.year, published.month, published.day, published.hour) == (2026, 12, 21, 10)
    assert published.tzinfo is not None
    # a date without a time zone is taken as UTC, so it can be compared with other dates
    published = read(result("Mon, 21 Dec 2026 10:00:00"))
    assert published.hour == 10
    assert published.utcoffset().total_seconds() == 0
    assert read(result(None)) is None
    assert read(result("")) is None
    assert read(result("not a date")) is None
