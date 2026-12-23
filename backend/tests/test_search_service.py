# Tests for the document search. Sample files only (test data): no real document,
# no real embedding API, and the vector database is an empty one in memory.
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.integrations import embedding_client
from app.integrations.embedding_client import EmbeddingResult
from app.integrations.vector_store_client import ChunkHit
from app.models.llm_usage import LLMUsage
from app.models.user import User
from app.services import search_service
from tests.test_chat import login_as
from tests.test_documents import upload, uploads  # noqa: F401  (uploads is a fixture)
from tests.test_pdf_service import LONG_TEXT, make_pdf

# 1. A sample report (test data): page 2 is about inventories, page 3 about revenue
SAMPLE_PDF = make_pdf(
    [
        LONG_TEXT,
        "Inventories were 2,500 in the sample year (test data)",
        "Revenue was 1,000 in the sample year (test data)",
    ]
)


# 2. Fake embedding (test data): the topic of a text decides the direction of its vector.
#    So a question about inventories lies close to the chunk about inventories.
def fake_vector(text):
    vector = [0.0] * settings.embedding_dimensions
    lower = text.lower()
    if "inventor" in lower or "stock" in lower:
        vector[0] = 1.0
    elif "revenue" in lower or "sales" in lower:
        vector[1] = 1.0
    else:
        vector[2] = 1.0
    return vector


# 3. Fixture: the upload setup, with the fake embedding above. It remembers every text sent.
@pytest.fixture
def search_setup(monkeypatch, uploads):  # noqa: F811
    sent = []

    def fake_embed_texts(texts):
        sent.extend(texts)
        vectors = [fake_vector(text) for text in texts]
        return EmbeddingResult(vectors=vectors, tokens=10 * len(texts), model="test-embedding")

    monkeypatch.setattr(embedding_client, "embed_texts", fake_embed_texts)
    return sent


# 4. Helper: log in, upload the sample report, and give back the user and the document id
def user_with_report(client, db_session, email):
    headers = login_as(client, email)
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]
    user = db_session.scalar(select(User).where(User.email == email))
    return user, document_id


# 5. A question finds the right page, with the figure in the text
def test_search_finds_the_right_page(client, db_session, search_setup):
    user, document_id = user_with_report(client, db_session, "a@example.com")

    hits = search_service.search_documents(db_session, user, "What were the inventories?")

    assert hits[0].document_id == document_id
    assert hits[0].page_number == 2
    assert "2,500" in hits[0].text


# 6. The keyword search also finds the page
def test_search_by_keyword(client, db_session, search_setup):
    user, _ = user_with_report(client, db_session, "a@example.com")

    hits = search_service.search_documents(db_session, user, "revenue")

    assert hits[0].page_number == 3


# 7. Another organization never sees the chunks
def test_search_other_organization_sees_nothing(client, db_session, search_setup):
    user_with_report(client, db_session, "a@example.com")
    login_as(client, "b@example.com")
    other_user = db_session.scalar(select(User).where(User.email == "b@example.com"))

    hits = search_service.search_documents(db_session, other_user, "What were the inventories?")

    assert hits == []


# 8. The search can be limited to chosen documents
def test_search_only_in_chosen_documents(client, db_session, search_setup):
    user, document_id = user_with_report(client, db_session, "a@example.com")
    question = "What were the inventories?"

    inside = search_service.search_documents(db_session, user, question, document_ids=[document_id])
    outside = search_service.search_documents(db_session, user, question, document_ids=[document_id + 999])

    assert inside[0].page_number == 2
    assert outside == []


# 9. An empty question, or an empty list of documents, makes no paid call
def test_search_without_question_costs_nothing(client, db_session, search_setup):
    user, _ = user_with_report(client, db_session, "a@example.com")
    sent_before = len(search_setup)

    assert search_service.search_documents(db_session, user, "   ") == []
    assert search_service.search_documents(db_session, user, "inventories", document_ids=[]) == []
    assert len(search_setup) == sent_before


# 10. A very long question is cut before it is sent to the embedding API
def test_long_question_is_cut(client, db_session, search_setup):
    user, _ = user_with_report(client, db_session, "a@example.com")

    search_service.search_documents(db_session, user, "inventories " * 200)

    assert len(search_setup[-1]) <= search_service.MAX_QUESTION_CHARS


# 11. The embedding of the question is recorded as usage
def test_search_records_usage(client, db_session, search_setup):
    user, _ = user_with_report(client, db_session, "a@example.com")

    search_service.search_documents(db_session, user, "What were the inventories?")

    usage = db_session.scalars(select(LLMUsage).where(LLMUsage.purpose == "document_search")).all()
    assert len(usage) == 1
    assert usage[0].organization_id == user.organization_id
    assert usage[0].input_tokens == 10


# 12. Helper: one search result with a given size (test data)
def make_hit(token_count):
    return ChunkHit(
        score=1.0,
        document_id=1,
        chunk_index=0,
        page_number=1,
        printed_page=None,
        text="sample text (test data)",
        token_count=token_count,
        has_table=False,
        from_ocr=False,
    )


# 13. The token limit: chunks are kept only while there is room
def test_limit_tokens():
    hits = [make_hit(600), make_hit(600), make_hit(600)]
    assert len(search_service.limit_tokens(hits)) == 2


# 14. The best chunk is kept even when it alone is over the limit
def test_limit_tokens_keeps_the_best_chunk():
    hits = [make_hit(2000), make_hit(100)]
    assert len(search_service.limit_tokens(hits)) == 1