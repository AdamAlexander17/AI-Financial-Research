# Tests for document upload. Sample files only, built in memory: no real document.
import hashlib
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.integrations import embedding_client, vector_store_client
from app.integrations.embedding_client import EmbeddingError, EmbeddingResult
from app.integrations.vector_store_client import VectorStoreError
from app.models.document import Document
from app.models.llm_usage import LLMUsage
from app.models.user import User
from app.services import document_service, pdf_service
from tests.conftest import TestSessionLocal
from tests.test_chat import login_as
from tests.test_pdf_service import LONG_TEXT, make_pdf


# 1. Fixture: uploads go to a temporary folder, and the background job uses the test database.
#    Nothing outside is touched: the embedding API is replaced by a fake (no cost),
#    and the vector database is an empty one in memory.
#    It also counts how often a PDF is really read and what was sent to the embedding API.
@pytest.fixture
def uploads(monkeypatch, tmp_path, vector_store):
    # files are written to a folder that pytest deletes afterwards
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    # the background job must not touch the real database
    monkeypatch.setattr(document_service, "open_session", TestSessionLocal)

    state = {"folder": tmp_path, "reads": 0, "embedded_texts": [], "vector_store": vector_store}

    # count the calls of read_pdf, then do the real work
    real_read_pdf = pdf_service.read_pdf

    def counting_read_pdf(data):
        state["reads"] += 1
        return real_read_pdf(data)

    monkeypatch.setattr(pdf_service, "read_pdf", counting_read_pdf)

    # fake embeddings (test data): one vector per text, 10,000 tokens per text
    def fake_embed_texts(texts):
        state["embedded_texts"].extend(texts)
        vectors = [[0.01 * (number + 1)] * settings.embedding_dimensions for number in range(len(texts))]
        return EmbeddingResult(vectors=vectors, tokens=10_000 * len(texts), model="test-embedding")

    monkeypatch.setattr(embedding_client, "embed_texts", fake_embed_texts)
    return state


# 2. Helper: send one file to the upload route
def upload(client, headers, data, filename="sample report.pdf"):
    files = {"file": (filename, data, "application/pdf")}
    return client.post("/documents", files=files, headers=headers)


SAMPLE_PDF = make_pdf([LONG_TEXT, "Revenue was 1000 in the sample year"])


# 3. No upload and no list without login
def test_documents_require_login(client, uploads):
    assert client.post("/documents", files={"file": ("a.pdf", SAMPLE_PDF)}).status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.get("/documents/1").status_code == 401
    assert uploads["reads"] == 0


# 4. An upload is accepted at once, and afterwards the document is ready
def test_upload_document(client, uploads):
    headers = login_as(client, "a@example.com")

    # 4a. the answer to the upload: accepted, still being read
    response = upload(client, headers, SAMPLE_PDF)
    assert response.status_code == 202
    body = response.json()
    assert body["filename"] == "sample report.pdf"
    assert body["file_size"] == len(SAMPLE_PDF)
    assert body["status"] == "processing"
    assert body["page_count"] is None
    assert "file_hash" not in body

    # 4b. the test client runs the background job before it returns, so now it is ready
    response = client.get(f"/documents/{body['id']}", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["error_message"] is None
    assert body["page_count"] == 2
    assert body["empty_pages"] == []
    assert body["ocr_pages"] == []
    assert body["processed_at"] is not None

    # 4c. the file is on disk under the name of its hash
    file_hash = hashlib.sha256(SAMPLE_PDF).hexdigest()
    stored = list(uploads["folder"].rglob("*.pdf"))
    assert len(stored) == 1
    assert stored[0].name == f"{file_hash}.pdf"
    assert stored[0].read_bytes() == SAMPLE_PDF


# 5. The same file again: the old document comes back and nothing is read a second time
def test_same_file_is_not_read_twice(client, uploads):
    headers = login_as(client, "a@example.com")
    first = upload(client, headers, SAMPLE_PDF)

    second = upload(client, headers, SAMPLE_PDF, filename="other name.pdf")

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["status"] == "ready"
    assert second.json()["filename"] == "sample report.pdf"
    assert uploads["reads"] == 1
    assert len(client.get("/documents", headers=headers).json()) == 1


# 6. Files we cannot accept are refused at once, and nothing is stored
def test_bad_uploads(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")

    response = upload(client, headers, b"")
    assert response.status_code == 400
    assert response.json()["detail"] == "The file is empty"

    response = upload(client, headers, b"This is a text file, not a PDF")
    assert response.status_code == 400
    assert response.json()["detail"] == "Only PDF files can be uploaded"

    monkeypatch.setattr(pdf_service, "MAX_FILE_BYTES", 10)
    response = upload(client, headers, SAMPLE_PDF)
    assert response.status_code == 400
    assert response.json()["detail"] == "The file is larger than 20 MB"

    assert client.get("/documents", headers=headers).json() == []
    assert list(uploads["folder"].rglob("*.pdf")) == []
    assert uploads["reads"] == 0


# 7. A broken PDF is accepted, then marked as failed with a clear message.
#    Uploading it again gives it a new try.
def test_broken_pdf_fails_and_can_be_tried_again(client, uploads):
    headers = login_as(client, "a@example.com")
    broken = b"%PDF-1.4\nthis is broken"

    response = upload(client, headers, broken)
    assert response.status_code == 202
    document_id = response.json()["id"]

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert body["error_message"] == "The PDF could not be read"
    assert body["page_count"] is None

    response = upload(client, headers, broken)
    assert response.status_code == 202
    assert response.json()["id"] == document_id
    assert uploads["reads"] == 2


# 8. An unexpected error: the document fails, and the user sees no inner details
def test_unexpected_error_is_not_shown(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")

    def failing_read_pdf(data):
        raise RuntimeError("inner detail that the user must not see")

    monkeypatch.setattr(pdf_service, "read_pdf", failing_read_pdf)

    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert body["error_message"] == "The file could not be processed"


# 9. One organization never sees the documents of another organization
def test_documents_are_separated_by_organization(client, uploads):
    headers_a = login_as(client, "a@example.com")
    headers_b = login_as(client, "b@example.com")
    document_id = upload(client, headers_a, SAMPLE_PDF).json()["id"]

    # 9a. B cannot open or list the document of A
    assert client.get(f"/documents/{document_id}", headers=headers_b).status_code == 404
    assert client.get("/documents", headers=headers_b).json() == []

    # 9b. B uploads the same file: B gets an own document, not the one of A
    response = upload(client, headers_b, SAMPLE_PDF)
    assert response.status_code == 202
    assert response.json()["id"] != document_id
    assert len(list(uploads["folder"].rglob("*.pdf"))) == 2

    # 9c. A still sees exactly one document
    assert len(client.get("/documents", headers=headers_a).json()) == 1


# 10. The file name from the user is never used as a path on disk
def test_file_name_cannot_leave_the_upload_folder(client, uploads):
    headers = login_as(client, "a@example.com")

    response = upload(client, headers, SAMPLE_PDF, filename="..\\..\\evil.pdf")

    assert response.status_code == 202
    assert response.json()["filename"] == "evil.pdf"
    stored = list(uploads["folder"].rglob("*"))
    assert [path.name for path in stored if path.is_file()] == [f"{hashlib.sha256(SAMPLE_PDF).hexdigest()}.pdf"]


# 11. A document that does not exist
def test_unknown_document(client, uploads):
    headers = login_as(client, "a@example.com")

    assert client.get("/documents/999", headers=headers).status_code == 404


# 12. Helper: the usage rows that were written for embeddings
def embedding_usage_rows():
    db = TestSessionLocal()
    try:
        return list(db.scalars(select(LLMUsage).where(LLMUsage.purpose == "document_chunks")))
    finally:
        db.close()


# 13. After the upload the chunks are in the vector database, and the cost is recorded
def test_document_is_indexed(client, uploads):
    headers = login_as(client, "a@example.com")

    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    # 13a. the document says how many chunks it has (two short pages = two chunks)
    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "ready"
    assert body["chunk_count"] == 2

    # 13b. both chunks went to the embedding API, with their text
    assert len(uploads["embedded_texts"]) == 2
    assert "Revenue was 1000" in uploads["embedded_texts"][1]

    # 13c. the chunks are stored with the facts we need for an answer
    points, _ = uploads["vector_store"].scroll(settings.qdrant_collection, limit=10, with_vectors=True)
    assert len(points) == 2
    point = sorted(points, key=lambda point: point.payload["chunk_index"])[1]
    assert point.payload["document_id"] == document_id
    assert point.payload["page_number"] == 2
    assert "Revenue was 1000" in point.payload["text"]
    assert len(point.vector[vector_store_client.DENSE_VECTOR]) == settings.embedding_dimensions
    assert len(point.vector[vector_store_client.SPARSE_VECTOR].indices) > 0

    # 13d. one usage row: 2 texts * 10,000 tokens at 0.02 dollars per million = 0.0004 dollars
    rows = embedding_usage_rows()
    assert len(rows) == 1
    assert rows[0].model == "test-embedding"
    assert rows[0].input_tokens == 20_000
    assert rows[0].output_tokens == 0
    assert settings.embedding_price_per_million == Decimal("0.02")
    assert rows[0].cost_usd == Decimal("0.000400")


# 14. The same file again costs nothing: no second embedding call, no second usage row
def test_same_file_is_not_embedded_twice(client, uploads):
    headers = login_as(client, "a@example.com")
    upload(client, headers, SAMPLE_PDF)

    upload(client, headers, SAMPLE_PDF)

    assert len(uploads["embedded_texts"]) == 2
    assert len(embedding_usage_rows()) == 1


# 15. The embedding API fails: the document fails, nothing is stored, a new try works
def test_embedding_error(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")
    working_embed_texts = embedding_client.embed_texts

    def failing_embed_texts(texts):
        raise EmbeddingError("The embeddings could not be made")

    monkeypatch.setattr(embedding_client, "embed_texts", failing_embed_texts)
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert body["error_message"] == "The document could not be indexed. Please try again later."
    assert body["chunk_count"] is None
    assert vector_store_client.count_chunks(1, document_id) == 0

    # the API works again: uploading the file again makes the document ready
    monkeypatch.setattr(embedding_client, "embed_texts", working_embed_texts)
    assert upload(client, headers, SAMPLE_PDF).status_code == 202
    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "ready"
    assert body["chunk_count"] == 2


# 16. The budget is used up: no embedding call is made at all
def test_budget_used_up(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))

    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert body["error_message"] == "The AI budget is used up, so the document could not be indexed"
    assert uploads["embedded_texts"] == []


# 17. The vector database fails while saving: the document fails with a clear message
def test_vector_store_error(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")

    def failing_save_chunks(chunks):
        raise VectorStoreError("The chunks could not be saved")

    monkeypatch.setattr(vector_store_client, "save_chunks", failing_save_chunks)
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert body["error_message"] == "The search index is not available. Please try again later."


# 18. The chunks of two organizations are kept apart in the vector database
def test_chunks_are_separated_by_organization(client, uploads):
    headers_a = login_as(client, "a@example.com")
    headers_b = login_as(client, "b@example.com")
    id_a = upload(client, headers_a, SAMPLE_PDF).json()["id"]
    id_b = upload(client, headers_b, SAMPLE_PDF).json()["id"]

    points, _ = uploads["vector_store"].scroll(settings.qdrant_collection, limit=10)
    owners = sorted((point.payload["organization_id"], point.payload["document_id"]) for point in points)

    assert len(points) == 4
    assert len({organization for organization, document in owners}) == 2
    assert {document for organization, document in owners} == {id_a, id_b}
    # the document of A cannot be counted with the organization of B
    organization_a = owners[0][0]
    organization_b = owners[-1][0]
    assert vector_store_client.count_chunks(organization_a, owners[0][1]) == 2
    assert vector_store_client.count_chunks(organization_b, owners[0][1]) == 0



# 20. A document that is "ready" but was never indexed is read again on the next upload
def test_upload_again_indexes_old_document(client, uploads):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    # make the row look like one from before indexing existed: no chunk count, no chunks
    with TestSessionLocal() as db:
        db.execute(update(Document).values(chunk_count=None))
        db.commit()
    vector_store_client.delete_document(1, document_id)

    # the same file again: accepted for reading, not answered as a duplicate
    response = upload(client, headers, SAMPLE_PDF)
    assert response.status_code == 202

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "ready"
    assert body["chunk_count"] >= 1

# 21. A document that was being read when the server stopped is marked as failed,
#     and the same file can then be uploaded again
def test_interrupted_document_is_marked_failed(client, uploads):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    # make the row look like the server died in the middle of the job
    with TestSessionLocal() as db:
        db.execute(update(Document).values(status="processing"))
        db.commit()

    # this is what the server does when it starts
    assert document_service.fail_interrupted_documents() == 1

    body = client.get(f"/documents/{document_id}", headers=headers).json()
    assert body["status"] == "failed"
    assert "upload it again" in body["error_message"]

    # the same file again: it gets a new try
    assert upload(client, headers, SAMPLE_PDF).status_code == 202


# 22. Delete: the row, the chunks and the file are gone, and the file can be uploaded again
def test_delete_document(client, uploads):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]
    assert vector_store_client.count_chunks(1, document_id) >= 1
    assert len(list(uploads["folder"].rglob("*.pdf"))) == 1

    response = client.delete(f"/documents/{document_id}", headers=headers)

    assert response.status_code == 204
    assert client.get(f"/documents/{document_id}", headers=headers).status_code == 404
    assert vector_store_client.count_chunks(1, document_id) == 0
    assert list(uploads["folder"].rglob("*.pdf")) == []
    # the same file is new again
    assert upload(client, headers, SAMPLE_PDF).status_code == 202


# 23. Delete needs a login, and an unknown document is "not found"
def test_delete_needs_login_and_a_real_document(client, uploads):
    headers = login_as(client, "a@example.com")
    assert client.delete("/documents/1").status_code == 401
    assert client.delete("/documents/999", headers=headers).status_code == 404


# 24. Another organization cannot delete the document: it is "not found" for them
def test_delete_other_organization(client, uploads):
    headers_a = login_as(client, "a@example.com")
    document_id = upload(client, headers_a, SAMPLE_PDF).json()["id"]
    headers_b = login_as(client, "b@example.com")

    response = client.delete(f"/documents/{document_id}", headers=headers_b)

    assert response.status_code == 404
    assert client.get(f"/documents/{document_id}", headers=headers_a).status_code == 200
    assert vector_store_client.count_chunks(1, document_id) >= 1


# 25. A document that is still being read cannot be deleted
def test_delete_while_processing(client, uploads):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]
    with TestSessionLocal() as db:
        db.execute(update(Document).values(status="processing"))
        db.commit()

    response = client.delete(f"/documents/{document_id}", headers=headers)

    assert response.status_code == 409
    assert client.get(f"/documents/{document_id}", headers=headers).status_code == 200


# 26. The vector database is down: nothing is deleted, so the user can try again
def test_delete_when_search_index_is_down(client, uploads, monkeypatch):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    def broken_delete(organization_id, document_id):
        raise VectorStoreError("The vector database is not available")

    monkeypatch.setattr(vector_store_client, "delete_document", broken_delete)

    response = client.delete(f"/documents/{document_id}", headers=headers)

    assert response.status_code == 503
    assert client.get(f"/documents/{document_id}", headers=headers).json()["status"] == "ready"
    assert len(list(uploads["folder"].rglob("*.pdf"))) == 1


# 27. A member who did not upload the document cannot delete it, an admin can
def test_delete_only_by_uploader_or_admin(client, uploads):
    headers = login_as(client, "a@example.com")
    document_id = upload(client, headers, SAMPLE_PDF).json()["id"]

    # the uploader becomes a plain member, and the document belongs to someone else
    with TestSessionLocal() as db:
        login_as(client, "b@example.com")
        other_user = db.scalar(select(User).where(User.email == "b@example.com"))
        db.execute(update(User).where(User.email == "a@example.com").values(role="member"))
        db.execute(update(Document).values(uploaded_by=other_user.id))
        db.commit()
    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == 403

    # as an admin the same user may delete it
    with TestSessionLocal() as db:
        db.execute(update(User).where(User.email == "a@example.com").values(role="admin"))
        db.commit()
    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == 204
