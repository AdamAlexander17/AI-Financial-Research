# Tests for embeddings. OpenAI is replaced by a fake: no network, no cost.
from decimal import Decimal
from types import SimpleNamespace

import pytest
from openai import OpenAIError
from sqlalchemy import select

from app.core.config import settings
from app.integrations import embedding_client
from app.integrations.embedding_client import EmbeddingError, EmbeddingResult
from app.models.llm_usage import LLMUsage
from app.models.organization import Organization
from app.models.user import User
from app.services import embedding_service
from app.services.usage_service import BudgetExceededError


# 1. Stand-in for the embedding part of the OpenAI client (test data).
#    The number in a vector is the length of its text, so a test can see which is which.
#    The answer comes back in the wrong order on purpose.
class FakeEmbeddings:
    def __init__(self, fail=False, size=None):
        self.calls = []
        self.fail = fail
        self.size = size or settings.embedding_dimensions

    def create(self, model, input):
        self.calls.append((model, list(input)))
        if self.fail:
            raise OpenAIError("inner detail that the user must not see")
        data = [
            SimpleNamespace(index=index, embedding=[float(len(text))] * self.size)
            for index, text in enumerate(input)
        ]
        usage = SimpleNamespace(total_tokens=10 * len(input))
        return SimpleNamespace(data=list(reversed(data)), usage=usage)


def use_fake(monkeypatch, fake):
    monkeypatch.setattr(embedding_client, "get_client", lambda: SimpleNamespace(embeddings=fake))


# 2. The vectors come back in the order of the texts, in batches, with the token count
def test_embed_texts_order_and_batches(monkeypatch):
    fake = FakeEmbeddings()
    use_fake(monkeypatch, fake)
    monkeypatch.setattr(embedding_client, "BATCH_SIZE", 2)

    result = embedding_client.embed_texts(["a", "bb", "ccc"])

    assert [vector[0] for vector in result.vectors] == [1.0, 2.0, 3.0]
    assert result.tokens == 30
    assert result.model == settings.embedding_model
    assert [len(texts) for model, texts in fake.calls] == [2, 1]
    assert fake.calls[0][0] == settings.embedding_model


# 3. No texts: the API is not called
def test_embed_no_texts(monkeypatch):
    fake = FakeEmbeddings()
    use_fake(monkeypatch, fake)

    assert embedding_client.embed_texts([]).vectors == []
    assert fake.calls == []


# 4. An API error becomes our own error, without the inner details
def test_embed_api_error(monkeypatch):
    use_fake(monkeypatch, FakeEmbeddings(fail=True))

    with pytest.raises(EmbeddingError) as info:
        embedding_client.embed_texts(["a"])
    assert "inner detail" not in str(info.value)


# 5. A vector of the wrong size is refused
def test_embed_wrong_vector_size(monkeypatch):
    use_fake(monkeypatch, FakeEmbeddings(size=3))

    with pytest.raises(EmbeddingError, match="wrong size"):
        embedding_client.embed_texts(["a"])


# 6. Helper: one organization and one user in the test database (test data)
def make_user(db_session):
    organization = Organization(name="Test Company")
    db_session.add(organization)
    db_session.flush()
    user = User(
        organization_id=organization.id,
        email="a@example.com",
        full_name="Test User",
        hashed_password="not a real hash",
    )
    db_session.add(user)
    db_session.commit()
    return user


# 7. Fake for the whole client call: 1,000,000 tokens, so the cost is easy to check
@pytest.fixture
def fake_embedding_call(monkeypatch):
    state = {"calls": 0}

    def fake_embed_texts(texts):
        state["calls"] += 1
        vectors = [[0.5] * settings.embedding_dimensions for text in texts]
        return EmbeddingResult(vectors=vectors, tokens=1_000_000, model="test-embedding")

    monkeypatch.setattr(embedding_client, "embed_texts", fake_embed_texts)
    return state


# 8. The service returns the vectors and writes one usage row with the embedding price
def test_service_records_usage(db_session, fake_embedding_call):
    user = make_user(db_session)

    vectors = embedding_service.embed_texts(db_session, user.organization_id, user.id, ["a", "b"], "document_chunks")

    assert len(vectors) == 2
    rows = list(db_session.scalars(select(LLMUsage)))
    assert len(rows) == 1
    assert rows[0].organization_id == user.organization_id
    assert rows[0].user_id == user.id
    assert rows[0].purpose == "document_chunks"
    assert rows[0].model == "test-embedding"
    assert rows[0].input_tokens == 1_000_000
    assert rows[0].output_tokens == 0
    # one million tokens cost exactly the price per million
    assert rows[0].cost_usd == settings.embedding_price_per_million


# 9. No budget left: no call and no usage row
def test_service_checks_budget(db_session, fake_embedding_call, monkeypatch):
    user = make_user(db_session)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))

    with pytest.raises(BudgetExceededError):
        embedding_service.embed_texts(db_session, user.organization_id, user.id, ["a"], "document_chunks")

    assert fake_embedding_call["calls"] == 0
    assert list(db_session.scalars(select(LLMUsage))) == []


# 10. No texts: nothing happens, even without budget
def test_service_no_texts(db_session, fake_embedding_call, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))

    assert embedding_service.embed_texts(db_session, 1, 1, [], "document_chunks") == []
    assert fake_embedding_call["calls"] == 0


# 11. A very small call (a short question) still gets its real cost, not zero
def test_small_cost_is_not_lost(db_session, monkeypatch):
    user = make_user(db_session)

    def fake_embed_texts(texts):
        vectors = [[0.5] * settings.embedding_dimensions for text in texts]
        return EmbeddingResult(vectors=vectors, tokens=12, model="test-embedding")

    monkeypatch.setattr(embedding_client, "embed_texts", fake_embed_texts)

    embedding_service.embed_texts(db_session, user.organization_id, user.id, ["a short question"], "document_search")

    db_session.expire_all()
    row = db_session.scalars(select(LLMUsage)).one()
    # 12 tokens at 0.02 dollars per million tokens
    assert settings.embedding_price_per_million == Decimal("0.02")
    assert row.cost_usd == Decimal("0.00000024")
