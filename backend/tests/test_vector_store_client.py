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


# Several pages in one request: one text per page, each with its own chunks in reading
# order, an empty text for a page without text, and nothing from the pages outside
def test_get_pages_text_gives_one_text_per_page(vector_store):
    points = [
        make_point(1, 7, 0, "page four"),
        make_point(1, 7, 3, "five, second part"),
        make_point(1, 7, 2, "five, first part"),
        make_point(1, 7, 4, "page seven"),
        make_point(1, 7, 5, "page eight"),
    ]
    for point, page_number in zip(points, [4, 5, 5, 7, 8]):
        point.page_number = page_number
    vector_store_client.save_chunks(points)

    assert vector_store_client.get_pages_text(1, 7, 5, 7) == [
        "five, first part\nfive, second part", "", "page seven",
    ]
    # one page is a list with one text
    assert vector_store_client.get_pages_text(1, 7, 4, 4) == ["page four"]
    # the same texts as the read of single pages
    for page_number in [4, 5, 6, 7, 8]:
        assert vector_store_client.get_pages_text(1, 7, page_number, page_number) == [
            vector_store_client.get_page_text(1, 7, page_number)
        ]


# The pages of another organization, or of another document, never come back
def test_get_pages_text_stays_inside_the_organization_and_the_document(vector_store):
    # the id of a point comes from the document and the chunk number, so the point of the
    # other organization gets another chunk number: with the same one it would overwrite ours
    mine = make_point(1, 7, 0, "our numbers")
    theirs = make_point(2, 7, 1, "their numbers")
    other_document = make_point(1, 8, 0, "another document")
    for point in [mine, theirs, other_document]:
        point.page_number = 1
    vector_store_client.save_chunks([mine, theirs, other_document])

    assert vector_store_client.get_pages_text(1, 7, 1, 2) == ["our numbers", ""]
    assert vector_store_client.get_pages_text(2, 7, 1, 2) == ["their numbers", ""]
    assert vector_store_client.get_pages_text(3, 7, 1, 2) == ["", ""]


# The request holds a limit. Only chunks of the asked pages may count against it: the
# other pages of the document must not use up the room of the answer.
def test_get_pages_text_limit_counts_only_the_asked_pages(vector_store, monkeypatch):
    monkeypatch.setattr(vector_store_client, "MAX_CHUNKS_PER_PAGE", 1)
    points = []
    for chunk_index in range(12):
        # make_point puts chunk 0 on page 1, chunk 1 on page 2, ...
        points.append(make_point(1, 7, chunk_index, f"page {chunk_index + 1}"))
    vector_store_client.save_chunks(points)

    # two pages are asked for, so the limit is 2 chunks: the last two of twelve pages,
    # two in the middle, and the first two
    assert vector_store_client.get_pages_text(1, 7, 11, 12) == ["page 11", "page 12"]
    assert vector_store_client.get_pages_text(1, 7, 5, 6) == ["page 5", "page 6"]
    assert vector_store_client.get_pages_text(1, 7, 1, 2) == ["page 1", "page 2"]


# The vector database is down: our own error, not a crash
def test_get_pages_text_when_the_server_is_down(vector_store, monkeypatch):
    dead = QdrantClient(url="http://localhost:1", timeout=1)
    monkeypatch.setattr(vector_store_client, "_client", dead)

    with pytest.raises(VectorStoreError):
        vector_store_client.get_pages_text(1, 7, 1, 10)


# The collection is there, but the read itself fails: our own error too
def test_get_pages_text_when_the_read_fails(vector_store, monkeypatch):
    vector_store_client.ensure_collection()

    def broken_scroll(**arguments):
        raise RuntimeError("connection lost")

    monkeypatch.setattr(vector_store, "scroll", broken_scroll)

    with pytest.raises(VectorStoreError):
        vector_store_client.get_pages_text(1, 7, 1, 10)


# The name "localhost" becomes the IPv4 address of the same machine: on Windows the name
# cost about 2 seconds on every request. Nothing else of the address changes.
def test_local_address_replaces_only_localhost():
    assert vector_store_client.local_address("http://localhost:6333") == "http://127.0.0.1:6333"
    assert vector_store_client.local_address("http://localhost") == "http://127.0.0.1"
    assert vector_store_client.local_address("https://LOCALHOST:6333/") == "https://127.0.0.1:6333/"

    # every other host stays as it is written
    for url in [
        "http://127.0.0.1:6333",
        "http://qdrant:6333",
        "https://my-cluster.example.com:6333",
        "http://localhost.example.com:6333",
        "http://mylocalhost:6333",
    ]:
        assert vector_store_client.local_address(url) == url


# The client is built with that address, and with the key and the timeout of the settings
def test_get_client_connects_to_the_local_address(monkeypatch):
    built = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            built.append((args, kwargs))

    monkeypatch.setattr(vector_store_client, "QdrantClient", FakeClient)
    monkeypatch.setattr(vector_store_client, "_client", None)
    monkeypatch.setattr(settings, "qdrant_url", "http://localhost:6333")
    monkeypatch.setattr(settings, "qdrant_api_key", "")
    monkeypatch.setattr(settings, "qdrant_timeout_seconds", 7)

    client = vector_store_client.get_client()

    assert built == [((), {"url": "http://127.0.0.1:6333", "api_key": None, "timeout": 7})]
    # the same client the next time: it is built once
    assert vector_store_client.get_client() is client
    assert len(built) == 1


# The memory mode of the tests is not an address and is left alone
def test_get_client_in_memory_mode(monkeypatch):
    built = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            built.append((args, kwargs))

    monkeypatch.setattr(vector_store_client, "QdrantClient", FakeClient)
    monkeypatch.setattr(vector_store_client, "_client", None)
    monkeypatch.setattr(settings, "qdrant_url", ":memory:")

    vector_store_client.get_client()

    assert built == [((":memory:",), {})]


# The pieces of several pages in one request: every page with its own pieces in
# reading order and the two facts of its page; an empty entry for a page without text
def test_get_pages_pieces_gives_the_pieces_of_every_page(vector_store):
    points = [
        make_point(1, 7, 0, "page four"),
        make_point(1, 7, 3, "five, second part"),
        make_point(1, 7, 2, "five, first part"),
        make_point(1, 7, 4, "page seven"),
        make_point(1, 7, 5, "page eight"),
    ]
    for point, page_number in zip(points, [4, 5, 5, 7, 8]):
        point.page_number = page_number
    # page five is a table page, page seven was read by OCR
    points[1].has_table = True
    points[2].has_table = True
    points[3].from_ocr = True
    vector_store_client.save_chunks(points)

    pages = vector_store_client.get_pages_pieces(1, 7, 5, 7)

    assert [page.page_number for page in pages] == [5, 6, 7]
    assert [page.pieces for page in pages] == [
        ["five, first part", "five, second part"], [], ["page seven"],
    ]
    assert [page.has_table for page in pages] == [True, False, False]
    assert [page.from_ocr for page in pages] == [False, False, True]
    # joined with a new line, the pieces are the text of the other reader
    for page in pages:
        assert "\n".join(page.pieces) == vector_store_client.get_page_text(1, 7, page.page_number)


# The pieces of another organization, or of another document, never come back
def test_get_pages_pieces_stays_inside_the_organization_and_the_document(vector_store):
    # the id of a point comes from the document and the chunk number, so the point of
    # the other organization gets another chunk number (see the test of get_pages_text)
    points = [
        make_point(1, 7, 0, "our numbers"),
        make_point(2, 7, 1, "their numbers"),
        make_point(1, 8, 0, "our other file"),
    ]
    for point in points:
        point.page_number = 1
    vector_store_client.save_chunks(points)

    assert [page.pieces for page in vector_store_client.get_pages_pieces(1, 7, 1, 2)] == [["our numbers"], []]
    assert [page.pieces for page in vector_store_client.get_pages_pieces(2, 7, 1, 2)] == [["their numbers"], []]
    assert [page.pieces for page in vector_store_client.get_pages_pieces(3, 7, 1, 2)] == [[], []]


# The server is down: a clear error, not a crash
def test_get_pages_pieces_when_the_server_is_down(vector_store, monkeypatch):
    dead = QdrantClient(url="http://localhost:1", timeout=1, check_compatibility=False)
    monkeypatch.setattr(vector_store_client, "_client", dead)

    with pytest.raises(VectorStoreError):
        vector_store_client.get_pages_pieces(1, 7, 1, 3)
