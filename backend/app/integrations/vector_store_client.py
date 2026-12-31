# The only file that talks to the vector database (Qdrant).

# 1. Imports
import logging

import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from qdrant_client import QdrantClient, models

from app.core.config import settings

logger = logging.getLogger("app.vector_store")



# 2. Names inside the collection
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"


# 3. Error for anything that goes wrong with the vector database
class VectorStoreError(Exception):
    pass


# 4. One client for the whole app. It is created on first use.
_client = None


# 4a. The address the client really connects to. On Windows the name "localhost" is tried
#     as IPv6 first; a Qdrant in Docker listens on IPv4 only, so EVERY request waited about
#     2 seconds for that first try to fail (measured: 2.05 s with "localhost", 0.02 s with
#     "127.0.0.1"). So "localhost" becomes the IPv4 address of the same machine. Any other
#     host stays as it is written.
LOCAL_NAME = "localhost"
LOCAL_NUMBER = "127.0.0.1"


def local_address(url: str) -> str:
    parts = urlsplit(url)
    if parts.hostname != LOCAL_NAME:
        return url
    # only the host changes: the port and the rest stay
    host = LOCAL_NUMBER
    if parts.port:
        host = f"{LOCAL_NUMBER}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))


def get_client() -> QdrantClient:
    global _client
    if _client is None:
        if settings.qdrant_url == ":memory:":
            # tests: everything lives in memory, no server needed
            _client = QdrantClient(":memory:")
        else:
            _client = QdrantClient(
                url=local_address(settings.qdrant_url),
                api_key=settings.qdrant_api_key or None,
                timeout=settings.qdrant_timeout_seconds,
            )
    return _client


# 5. Create the collection if it does not exist yet. Safe to call many times.
def ensure_collection() -> None:
    client = get_client()
    try:
        if client.collection_exists(settings.qdrant_collection):
            return
        client.create_collection(
            collection_name=settings.qdrant_collection,
            # dense vector: the meaning of the text (from the embedding model)
            vectors_config={
                DENSE_VECTOR: models.VectorParams(
                    size=settings.embedding_dimensions,
                    distance=models.Distance.COSINE,
                )
            },
            # sparse vector: the words of the text, weighted like BM25 keyword search
            sparse_vectors_config={
                SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)
            },
        )
        # fast filtering by organization and by document (the memory mode needs no index)
        if settings.qdrant_url != ":memory:":
            for field in ["organization_id", "document_id"]:
                client.create_payload_index(
                    collection_name=settings.qdrant_collection,
                    field_name=field,
                    field_schema=models.PayloadSchemaType.INTEGER,
                )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "ensure_collection"})
        raise VectorStoreError("The vector database is not available") from error


# 6. Is the vector database reachable?
def is_available() -> bool:
    try:
        get_client().get_collections()
    except Exception:
        return False
    return True





# 7. How many chunks we send to the database in one request
UPSERT_BATCH = 100


# 8. One chunk, ready to be stored: its facts, its text and its two vectors
#    dense  = the embedding (the meaning)
#    sparse = the words (indices and values from sparse_service)
@dataclass
class ChunkPoint:
    organization_id: int
    document_id: int
    chunk_index: int
    page_number: int
    printed_page: str | None
    text: str
    token_count: int
    has_table: bool
    from_ocr: bool
    dense: list[float]
    sparse_indices: list[int]
    sparse_values: list[float]


# 9. The id of a chunk in the vector database.
#    It is built from the document id and the position of the chunk, so the same chunk
#    always gets the same id. Saving a document a second time then replaces its old
#    chunks instead of adding copies.
def point_id(document_id: int, chunk_index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"document/{document_id}/chunk/{chunk_index}"))


# 10. The filter "only the chunks of this document of this organization".
#     The organization is always part of it, so a wrong document id can never
#     reach the chunks of another organization.
def document_filter(organization_id: int, document_id: int) -> models.Filter:
    return models.Filter(
        must=[
            models.FieldCondition(key="organization_id", match=models.MatchValue(value=organization_id)),
            models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)),
        ]
    )


# 11. Save chunks. A chunk that is already there is replaced.
def save_chunks(chunks: list[ChunkPoint]) -> None:
    ensure_collection()
    client = get_client()
    try:
        # 11a. send the chunks in groups of UPSERT_BATCH
        for start in range(0, len(chunks), UPSERT_BATCH):
            points = []
            for chunk in chunks[start : start + UPSERT_BATCH]:
                points.append(
                    models.PointStruct(
                        id=point_id(chunk.document_id, chunk.chunk_index),
                        # 11b. the two vectors that the search uses
                        vector={
                            DENSE_VECTOR: chunk.dense,
                            SPARSE_VECTOR: models.SparseVector(
                                indices=chunk.sparse_indices, values=chunk.sparse_values
                            ),
                        },
                        # 11c. the payload: what we get back with a search result
                        payload={
                            "organization_id": chunk.organization_id,
                            "document_id": chunk.document_id,
                            "chunk_index": chunk.chunk_index,
                            "page_number": chunk.page_number,
                            "printed_page": chunk.printed_page,
                            "text": chunk.text,
                            "token_count": chunk.token_count,
                            "has_table": chunk.has_table,
                            "from_ocr": chunk.from_ocr,
                        },
                    )
                )
            # wait=True: come back only when the chunks are really stored
            client.upsert(collection_name=settings.qdrant_collection, points=points, wait=True)
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "save_chunks"})
        raise VectorStoreError("The chunks could not be saved") from error


# 12. Delete all chunks of one document
def delete_document(organization_id: int, document_id: int) -> None:
    ensure_collection()
    try:
        get_client().delete(
            collection_name=settings.qdrant_collection,
            points_selector=models.FilterSelector(filter=document_filter(organization_id, document_id)),
            wait=True,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "delete_document"})
        raise VectorStoreError("The chunks could not be deleted") from error


# 13. Number of chunks of one document that are stored
def count_chunks(organization_id: int, document_id: int) -> int:
    ensure_collection()
    try:
        result = get_client().count(
            collection_name=settings.qdrant_collection,
            count_filter=document_filter(organization_id, document_id),
            exact=True,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "count_chunks"})
        raise VectorStoreError("The chunks could not be counted") from error
    return result.count




# 14. How many chunks each of the two searches may bring before they are mixed
PREFETCH_LIMIT = 20


# 15. One search result: a chunk and how well it fits the question
@dataclass
class ChunkHit:
    score: float
    document_id: int
    chunk_index: int
    page_number: int
    printed_page: str | None
    text: str
    token_count: int
    has_table: bool
    from_ocr: bool


# 16. The filter for a search: always the organization, and if wanted only some documents.
#     This filter is the wall between organizations. It is built here, from values that
#     come from the login, and no search can run without it.
def search_filter(organization_id: int, document_ids: list[int] | None) -> models.Filter:
    must = [
        models.FieldCondition(key="organization_id", match=models.MatchValue(value=organization_id))
    ]
    if document_ids is not None:
        must.append(models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids)))
    return models.Filter(must=must)


# 17. Hybrid search: find the chunks that fit a question best.
#     dense  = the embedding of the question (search by meaning)
#     sparse = the words of the question (search by keywords)
#     Both searches run inside the vector database. Their two result lists are mixed
#     with RRF: a chunk that is near the top of both lists ends up at the very top.
def search_chunks(
    organization_id: int,
    dense: list[float],
    sparse_indices: list[int],
    sparse_values: list[float],
    document_ids: list[int] | None = None,
    limit: int = 5,
) -> list[ChunkHit]:
    ensure_collection()
    chunk_filter = search_filter(organization_id, document_ids)

    # 17a. first search: by meaning
    prefetch = [
        models.Prefetch(query=dense, using=DENSE_VECTOR, filter=chunk_filter, limit=PREFETCH_LIMIT)
    ]
    # 17b. second search: by keywords (skipped when the question has no real words)
    if sparse_indices:
        prefetch.append(
            models.Prefetch(
                query=models.SparseVector(indices=sparse_indices, values=sparse_values),
                using=SPARSE_VECTOR,
                filter=chunk_filter,
                limit=PREFETCH_LIMIT,
            )
        )

    # 17c. mix the two lists (RRF) and take the best ones
    try:
        result = get_client().query_points(
            collection_name=settings.qdrant_collection,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=chunk_filter,
            limit=limit,
            with_payload=True,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "search_chunks"})
        raise VectorStoreError("The search index is not available") from error

    # 17d. turn the database points into our own simple objects
    hits = []
    for point in result.points:
        payload = point.payload
        hits.append(
            ChunkHit(
                score=point.score,
                document_id=payload["document_id"],
                chunk_index=payload["chunk_index"],
                page_number=payload["page_number"],
                printed_page=payload.get("printed_page"),
                text=payload["text"],
                token_count=payload["token_count"],
                has_table=payload["has_table"],
                from_ocr=payload["from_ocr"],
            )
        )
    return hits





# 18. All the text of one page of one document, in reading order.
#     A page is saved as several chunks. This reads them all and joins them.
#     No search and no embedding happens here, so it costs nothing.
MAX_CHUNKS_PER_PAGE = 50


def get_page_text(organization_id: int, document_id: int, page_number: int) -> str:
    ensure_collection()

    # 18a. the filter: this organization, this document, this page.
    #      document_filter() already holds the organization, so a wrong document id
    #      can never reach the pages of another organization.
    page_filter = document_filter(organization_id, document_id)
    page_filter.must.append(
        models.FieldCondition(key="page_number", match=models.MatchValue(value=page_number))
    )

    # 18b. "scroll" lists the points that pass a filter, without any search
    try:
        points, _ = get_client().scroll(
            collection_name=settings.qdrant_collection,
            scroll_filter=page_filter,
            limit=MAX_CHUNKS_PER_PAGE,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "get_page_text"})
        raise VectorStoreError("The page could not be read") from error

    # 18c. put the chunks back in the order they had on the page, then join them
    points.sort(key=lambda point: point.payload["chunk_index"])
    return "\n".join(point.payload["text"] for point in points)


# 18d. The text of several pages that follow each other, in ONE request: one text for
#      every page from first_page to last_page: one round trip to the database, not one
#      for every page.
def get_pages_text(
    organization_id: int, document_id: int, first_page: int, last_page: int
) -> list[str]:
    ensure_collection()

    # the same wall as in get_page_text: this organization, this document
    pages_filter = document_filter(organization_id, document_id)
    pages_filter.must.append(
        models.FieldCondition(
            key="page_number", range=models.Range(gte=first_page, lte=last_page)
        )
    )
    page_count = last_page - first_page + 1

    try:
        points, _ = get_client().scroll(
            collection_name=settings.qdrant_collection,
            scroll_filter=pages_filter,
            limit=MAX_CHUNKS_PER_PAGE * page_count,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "get_pages_text"})
        raise VectorStoreError("The pages could not be read") from error

    # the chunks in the order of the document, then one text per page
    points.sort(key=lambda point: point.payload["chunk_index"])
    texts = []
    for page_number in range(first_page, last_page + 1):
        parts = []
        for point in points:
            if point.payload["page_number"] == page_number:
                parts.append(point.payload["text"])
        texts.append("\n".join(parts))
    return texts


# 19. The pieces of several pages that follow each other, in ONE request.
#     get_pages_text joins the pieces of a page, and a joined page holds some lines
#     twice (see chunk_service, section 9). A reader that needs the page as it was
#     printed asks for the pieces and takes the repeated lines out again
#     (chunk_service.join_pieces).
#     No search and no embedding happens here, so it costs nothing.
@dataclass
class StoredPage:
    page_number: int
    # the pieces of the page, in the order they have on the page; [] for an empty page
    pieces: list[str]
    # True when the page was stored as a table page
    has_table: bool
    # True when the page was read by OCR (a digit can be misread)
    from_ocr: bool


def get_pages_pieces(
    organization_id: int, document_id: int, first_page: int, last_page: int
) -> list[StoredPage]:
    ensure_collection()

    # the same wall as in get_page_text: this organization, this document
    pages_filter = document_filter(organization_id, document_id)
    pages_filter.must.append(
        models.FieldCondition(
            key="page_number", range=models.Range(gte=first_page, lte=last_page)
        )
    )
    page_count = last_page - first_page + 1

    try:
        points, _ = get_client().scroll(
            collection_name=settings.qdrant_collection,
            scroll_filter=pages_filter,
            limit=MAX_CHUNKS_PER_PAGE * page_count,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as error:
        logger.warning("vector store failed", extra={"step": "get_pages_pieces"})
        raise VectorStoreError("The pages could not be read") from error

    # the chunks in the order of the document, then one entry per page
    points.sort(key=lambda point: point.payload["chunk_index"])
    pages = []
    for page_number in range(first_page, last_page + 1):
        page = StoredPage(page_number=page_number, pieces=[], has_table=False, from_ocr=False)
        for point in points:
            if point.payload["page_number"] != page_number:
                continue
            page.pieces.append(point.payload["text"])
            # every chunk of a page carries the same two facts about its page
            page.has_table = bool(point.payload.get("has_table"))
            page.from_ocr = bool(point.payload.get("from_ocr"))
        pages.append(page)
    return pages
