# 1. Imports
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.web_search import WebSearch


# 2. Save the record of one web search
def create_search(
    db: Session,
    organization_id: int,
    user_id: int,
    query: str,
    topic: str,
    result_count: int,
) -> WebSearch:
    search = WebSearch(
        organization_id=organization_id,
        user_id=user_id,
        query=query,
        topic=topic,
        result_count=result_count,
    )
    db.add(search)
    db.flush()
    return search


# 3. Number of searches of the whole app since a point in time
def count_all_since(db: Session, since: datetime) -> int:
    count = db.scalar(
        select(func.count(WebSearch.id)).where(WebSearch.created_at >= since)
    )
    return count or 0


# 4. Number of searches of one organization since a point in time
def count_organization_since(db: Session, organization_id: int, since: datetime) -> int:
    count = db.scalar(
        select(func.count(WebSearch.id)).where(
            WebSearch.organization_id == organization_id,
            WebSearch.created_at >= since,
        )
    )
    return count or 0