# The only file that talks to the web search service (Tavily).

# 1. Imports
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from app.core.config import settings

logger = logging.getLogger("app.web_search")

SEARCH_URL = "https://api.tavily.com/search"
SOURCE = "Tavily web search"

# 2. Limits: they keep the cost and the text sent to the LLM small
MAX_QUERY_CHARS = 200
MAX_CONTENT_CHARS = 500
ALLOWED_TOPICS = ["general", "news", "finance"]
#    "only pages published in the last ...": the words the search service knows
ALLOWED_TIME_RANGES = ["day", "week", "month", "year"]


# 3. Error for anything that goes wrong with the search service
class WebSearchError(Exception):
    pass


# 4. One search result. The text comes from a web page, so it is untrusted.
@dataclass
class WebResult:
    title: str
    url: str
    content: str
    published_date: str | None


# 5. Search the web. One call costs one Tavily credit.
#    domains: only pages of these sites come back ("ibef.org"). Empty means every site.
#    time_range: only pages published in the last "day", "week", "month" or "year".
#    max_chars: how much of the text of one page is kept.
def search_web(
    query: str,
    topic: str = "general",
    domains: list[str] | None = None,
    time_range: str | None = None,
    max_chars: int = MAX_CONTENT_CHARS,
) -> list[WebResult]:
    query = query.strip()
    if not query:
        raise WebSearchError("The search query is empty")
    if len(query) > MAX_QUERY_CHARS:
        raise WebSearchError("The search query is too long")
    if topic not in ALLOWED_TOPICS:
        raise WebSearchError(f"Unknown topic {topic}")
    if time_range is not None and time_range not in ALLOWED_TIME_RANGES:
        raise WebSearchError(f"Unknown time range {time_range}")
    if not settings.tavily_api_key:
        raise WebSearchError("Web search is not configured")

    # 5a. the request. "basic" is the depth that costs one credit.
    body = {
        "query": query,
        "topic": topic,
        "search_depth": "basic",
        "max_results": settings.web_search_max_results,
        "include_published_date": True,
    }
    if domains:
        body["include_domains"] = list(domains)
    if time_range:
        body["time_range"] = time_range
    try:
        response = httpx.post(
            SEARCH_URL,
            headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
            json=body,
            timeout=settings.web_search_timeout_seconds,
        )
    except httpx.HTTPError as error:
        raise WebSearchError("Could not reach the web search service") from error

    # 5b. the status code only, never the key or the full body
    if response.status_code != 200:
        logger.warning("web search failed", extra={"status_code": response.status_code})
        raise WebSearchError(f"Web search failed with status {response.status_code}")

    # 5c. keep only results with a link, and cut long text
    results = []
    for item in response.json().get("results", []):
        if not item.get("url"):
            continue
        results.append(
            WebResult(
                title=(item.get("title") or item["url"])[:200],
                url=item["url"],
                content=(item.get("content") or "")[:max_chars],
                published_date=item.get("published_date"),
            )
        )
    return results


# 6. The published date of one result as a real date, or None when it is missing or
#    cannot be read. The search service sends dates like "Mon, 05 Oct 2026 08:25:00 GMT".
#    It is the service's best guess of when the page was published or last updated.
def read_published_date(result: WebResult) -> datetime | None:
    if not result.published_date:
        return None
    try:
        published = parsedate_to_datetime(result.published_date)
    except (TypeError, ValueError):
        return None
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    return published