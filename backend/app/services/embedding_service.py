# The single entry point to embeddings for the whole app.
# It does three things in a fixed order: check the budget, call the API, record the cost.

# 1. Imports
import logging

from sqlalchemy.orm import Session

from app.integrations import embedding_client
from app.services import usage_service

logger = logging.getLogger("app.embeddings")


# 2. Make the embeddings of some texts for one organization.
#    Returns one vector for every text, in the same order.
#    purpose says why we did it, for example "document_chunks" or "document_search".
def embed_texts(
    db: Session,
    organization_id: int,
    user_id: int,
    texts: list[str],
    purpose: str,
) -> list[list[float]]:
    # 2a. nothing to embed: no budget check, no call, no usage row
    if not texts:
        return []

    # 2b. stop before we spend money if the budget is used up
    usage_service.check_budget(db)

    # 2c. call the embedding API
    result = embedding_client.embed_texts(texts)

    # 2d. write down what it cost
    usage = usage_service.record_embedding_usage(
        db,
        organization_id=organization_id,
        user_id=user_id,
        model=result.model,
        purpose=purpose,
        tokens=result.tokens,
    )

    logger.info(
        "embedding call",
        extra={
            "data": {
                "purpose": purpose,
                "model": result.model,
                "texts": len(texts),
                "tokens": result.tokens,
                "cost_usd": usage.cost_usd,
            }
        },
    )
    return result.vectors