# Search service: find the parts of the uploaded documents that fit a question.
# No LLM call happens here. The only paid step is one small embedding of the question.

import logging

from sqlalchemy.orm import Session

from app.integrations import vector_store_client
from app.integrations.vector_store_client import ChunkHit
from app.models.user import User
from app.services import embedding_service, sparse_service

logger = logging.getLogger(__name__)

# 1. Limits that keep the cost of every question small and fixed
MAX_HITS = 5              # at most this many chunks go back
MAX_TOKENS = 1500         # at most this many tokens of document text go back
MAX_QUESTION_CHARS = 500  # a longer question is cut before it is embedded


# 2. Keep the best chunks until the token limit is reached.
#    The hits come sorted, best first, so we stop at the first one that does not fit.
def limit_tokens(hits: list[ChunkHit]) -> list[ChunkHit]:
    kept = []
    total = 0
    for hit in hits:
        # 2a. the best chunk is always kept, the others only while there is room
        if kept and total + hit.token_count > MAX_TOKENS:
            break
        kept.append(hit)
        total += hit.token_count
    return kept


# 3. Search the documents of the user's organization for a question
def search_documents(
    db: Session,
    user: User,
    question: str,
    document_ids: list[int] | None = None,
) -> list[ChunkHit]:
    # 3a. tidy the question: no extra spaces, not longer than the limit
    question = " ".join(question.split())[:MAX_QUESTION_CHARS]

    # 3b. nothing to search for, or an empty list of documents: no paid call is made
    if not question or document_ids == []:
        return []

    # 3c. search by meaning needs the embedding of the question (budget is checked inside)
    vectors = embedding_service.embed_texts(
        db, user.organization_id, user.id, [question], purpose="document_search"
    )

    # 3d. search by keywords needs the words of the question
    sparse_indices, sparse_values = sparse_service.query_vector(question)

    # 3e. hybrid search, always inside the user's own organization
    hits = vector_store_client.search_chunks(
        organization_id=user.organization_id,
        dense=vectors[0],
        sparse_indices=sparse_indices,
        sparse_values=sparse_values,
        document_ids=document_ids,
        limit=MAX_HITS,
    )

    # 3f. cut the result to the token limit
    hits = limit_tokens(hits)

    # 3g. log only numbers, never the question or the document text
    logger.info(
        "document search",
        extra={"organization_id": user.organization_id, "hits": len(hits)},
    )
    return hits