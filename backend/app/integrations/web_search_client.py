# The only file that talks to the web search service (Tavily).

# 1. Imports
import logging
from dataclasses import dataclass

import httpx

from app.core.config import settings

logger = logging.getLogger("app.web_search")

SEARCH_URL = "https://api.tavily.com/search"
SOURCE = "Tavily web search"

# 2. Limits: they keep the cost and the text sent to the LLM small
MAX_QUERY_CHARS = 200
MAX_CONTENT_CHARS = 500
ALLOWED_TOPICS = ["general", "news", "finance"]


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
def search_web(query: str, topic: str = "general") -> list[WebResult]:
    query = query.strip()
    if not query:
        raise WebSearchError("The search query is empty")
    if len(query) > MAX_QUERY_CHARS:
        raise WebSearchError("The search query is too long")
    if topic not in ALLOWED_TOPICS:
        raise WebSearchError(f"Unknown topic {topic}")
    if not settings.tavily_api_key:
        raise WebSearchError("Web search is not configured")

    # 5a. the request
    try:
        response = httpx.post(
            SEARCH_URL,
            headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
            json={
                "query": query,
                "topic": topic,
                "search_depth": "basic",
                "max_results": settings.web_search_max_results,
                "include_published_date": True,
            },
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
                content=(item.get("content") or "")[:MAX_CONTENT_CHARS],
                published_date=item.get("published_date"),
            )
        )
    return results