# Tests for the vector store client. They use Qdrant in memory: no Docker, no network.
import pytest
from qdrant_client import QdrantClient, models

from app.core.config import settings
from app.integrations import vector_store_client
from app.integrations.vector_store_client import ChunkPoint, VectorStoreError
from app.services import sparse_service


# 1. The collection is created once, with a dense and a sparse vector
def test_ensure_collection(vector_store):
    vector_store_client.ensure_collection()
    vector_store_client.ensure_collection()

    info = vector_store.get_collection(settings.qdrant_collection)
    assert info.config.params.vectors["dense"].size == 1536
    assert "sparse" in info.config.params.sparse_vectors


# 2. A filter on organization_id keeps the data of another organization out
def test_points_are_filtered_by_organization(vector_store):
    vector_store_client.ensure_collection()
    name = settings.qdrant_collection
    points = []
    for point_id, organization_id in [(1, 1), (2, 2)]:
        points.append(
            models.PointStruct(
                id=point_id,
                vector={
                    "dense": [0.1] * 1536,
                    "sparse": models.SparseVector(indices=[7], values=[1.0]),
                },
                payload={"organization_id": organization_id, "document_id": 1},
            )
        )
    vector_store.upsert(name, points)

    only_first = models.Filter(
        must=[models.FieldCondition(key="organization_id", match=models.MatchValue(value=1))]
    )
    by_meaning = vector_store.query_points(
        name, query=[0.1] * 1536, using="dense", query_filter=only_first, limit=10
    )
    by_words = vector_store.query_points(
        name,
        query=models.SparseVector(indices=[7], values=[1.0]),
        using="sparse",
        query_filter=only_first,
        limit=10,
    )

    assert [point.id for point in by_meaning.points] == [1]
    assert [point.id for point in by_words.points] == [1]


# 3. The database answers
def test_is_available(vector_store):
    assert vector_store_client.is_available() is True


# 4. The server is down: a clear error, not a crash
def test_server_down(vector_store, monkeypatch):
    dead = QdrantClient(url="http://localhost:1", timeout=1, check_compatibility=False)
    monkeypatch.setattr(vector_store_client, "_client", dead)

    assert vector_store_client.is_available() is False
    with pytest.raises(VectorStoreError):
        vector_store_client.ensure_collection()

# Helper: one chunk ready to store (test data). The dense vector is the same number 1536 times.
def make_point(organization_id, document_id, chunk_index, text):
    indices, values = sparse_service.document_vector(text)
    return ChunkPoint(
        organization_id=organization_id,
        document_id=document_id,
        chunk_index=chunk_index,
        page_number=chunk_index + 1,
        printed_page=None,
        text=text,
        token_count=5,
        has_table=False,
        from_ocr=False,
        dense=[0.1 * (chunk_index + 1)] * settings.embedding_dimensions,
        sparse_indices=indices,
        sparse_values=values,
    )


# The id of a chunk is always the same, and different for another chunk or document
def test_point_id():
    assert vector_store_client.point_id(7, 0) == vector_store_client.point_id(7, 0)
    assert vector_store_client.point_id(7, 0) != vector_store_client.point_id(7, 1)
    assert vector_store_client.point_id(7, 0) != vector_store_client.point_id(8, 0)


# Chunks are saved and counted per document and per organization
def test_save_and_count_chunks(vector_store):
    vector_store_client.save_chunks(
        [
            make_point(1, 7, 0, "Inventories were 32,900.69 lakhs (test data)"),
            make_point(1, 7, 1, "Borrowings fell to 125.00"),
            make_point(2, 9, 0, "Inventories of another organization"),
        ]
    )

    assert vector_store_client.count_chunks(1, 7) == 2
    assert vector_store_client.count_chunks(2, 9) == 1
    # the right document id with the wrong organization finds nothing
    assert vector_store_client.count_chunks(2, 7) == 0


# Saving a chunk again replaces it: no copy
def test_save_chunks_again_replaces(vector_store):
    vector_store_client.save_chunks([make_point(1, 7, 0, "old text")])
    vector_store_client.save_chunks([make_point(1, 7, 0, "new text")])

    assert vector_store_client.count_chunks(1, 7) == 1
    points, _ = vector_store.scroll(settings.qdrant_collection, limit=10)
    assert points[0].payload["text"] == "new text"
    assert points[0].payload["page_number"] == 1


# A stored chunk is found by its words, and only inside its own organization
def test_keyword_search_finds_a_stored_chunk(vector_store):
    vector_store_client.save_chunks(
        [
            make_point(1, 7, 0, "Inventories were 32,900.69 lakhs (test data)"),
            make_point(1, 7, 1, "Borrowings fell to 125.00"),
            make_point(2, 9, 0, "Inventories were 32,900.69 lakhs in another organization"),
        ]
    )
    indices, values = sparse_service.query_vector("inventories 32900.69")

    result = vector_store.query_points(
        settings.qdrant_collection,
        query=models.SparseVector(indices=indices, values=values),
        using=vector_store_client.SPARSE_VECTOR,
        query_filter=models.Filter(
            must=[models.FieldCondition(key="organization_id", match=models.MatchValue(value=1))]
        ),
        limit=5,
    )

    assert result.points[0].payload["text"] == "Inventories were 32,900.69 lakhs (test data)"
    assert all(point.payload["organization_id"] == 1 for point in result.points)


# Deleting a document removes its chunks only, and only with the right organization
def test_delete_document(vector_store):
    vector_store_client.save_chunks(
        [make_point(1, 7, 0, "first"), make_point(1, 7, 1, "second"), make_point(2, 9, 0, "other")]
    )

    vector_store_client.delete_document(2, 7)
    assert vector_store_client.count_chunks(1, 7) == 2

    vector_store_client.delete_document(1, 7)
    assert vector_store_client.count_chunks(1, 7) == 0
    assert vector_store_client.count_chunks(2, 9) == 1


# Saving an empty list is not an error
def test_save_no_chunks(vector_store):
    vector_store_client.save_chunks([])


# The text of one page: its chunks joined in reading order, and nothing from other pages
def test_get_page_text_joins_the_chunks_of_one_page(vector_store):
    # three chunks of page 5, saved out of order, and one chunk of page 6
    points = [
        make_point(1, 7, 2, "third part"),
        make_point(1, 7, 0, "first part"),
        make_point(1, 7, 1, "second part"),
        make_point(1, 7, 3, "another page"),
    ]
    for point in points[:3]:
        point.page_number = 5
    points[3].page_number = 6
    vector_store_client.save_chunks(points)

    assert vector_store_client.get_page_text(1, 7, 5) == "first part\nsecond part\nthird part"
    assert vector_store_client.get_page_text(1, 7, 6) == "another page"


# A page that is not there, or a document of another organization, gives an empty text
def test_get_page_text_is_empty_for_a_wrong_page_or_organization(vector_store):
    point = make_point(1, 7, 0, "secret numbers")
    point.page_number = 5
    vector_store_client.save_chunks([point])

    assert vector_store_client.get_page_text(1, 7, 99) == ""
    # organization 2 asks for the document of organization 1: nothing comes back
    assert vector_store_client.get_page_text(2, 7, 5) == ""


# The vector database is down: our own error, not a crash
def test_get_page_text_when_the_server_is_down(vector_store, monkeypatch):
    dead = QdrantClient(url="http://localhost:1", timeout=1)
    monkeypatch.setattr(vector_store_client, "_client", dead)

    with pytest.raises(VectorStoreError):
        vector_store_client.get_page_text(1, 7, 5)
