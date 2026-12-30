# 1. Imports
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations import web_search_client
from app.integrations.web_search_client import WebResult
from app.models.user import User
from app.repositories import web_search_repository


# 2. Error raised when a search limit is used up
class WebSearchLimitError(Exception):
    pass


# 3. Helpers: the start of today and of this month (UTC)
def start_of_today() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def start_of_month() -> datetime:
    return start_of_today().replace(day=1)


# 4. BEFORE a search: is there a search left?
def check_limits(db: Session, user: User) -> None:
    # 4a. the whole app: stay inside the free monthly credits
    month_count = web_search_repository.count_all_since(db, start_of_month())
    if month_count >= settings.web_search_monthly_limit:
        raise WebSearchLimitError("The monthly web search limit is used up")

    # 4b. one organization: it cannot use up everybody's searches in one day
    day_count = web_search_repository.count_organization_since(
        db, user.organization_id, start_of_today()
    )
    if day_count >= settings.web_search_daily_limit:
        raise WebSearchLimitError("The daily web search limit is used up")


# 5. Search the web for one user: check the limits, search, record the search.
#    domains, time_range and max_chars are passed on to the search only when they are
#    given (see web_search_client.search_web). The chat tool gives none of them.
def search(
    db: Session,
    user: User,
    query: str,
    topic: str = "general",
    domains: list[str] | None = None,
    time_range: str | None = None,
    max_chars: int | None = None,
) -> list[WebResult]:
    check_limits(db, user)

    options = {}
    if domains:
        options["domains"] = domains
    if time_range:
        options["time_range"] = time_range
    if max_chars:
        options["max_chars"] = max_chars
    results = web_search_client.search_web(query, topic, **options)

    web_search_repository.create_search(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        query=query.strip(),
        topic=topic,
        result_count=len(results),
    )
    db.commit()
    return results