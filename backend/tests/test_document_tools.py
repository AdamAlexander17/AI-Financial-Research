# Tests for the document search tool of the chat. Sample data only (test data).
import threading

from sqlalchemy import select

from app.integrations import vector_store_client
from app.integrations.vector_store_client import ChunkHit, VectorStoreError
from app.models.user import User
from app.tools import document_tools
from tests.test_chat import login_as
from tests.test_documents import upload, uploads  # noqa: F401  (uploads is a fixture)
from tests.test_search_service import SAMPLE_PDF, search_setup  # noqa: F401  (fixture)


# 1. Helper: the search tool for one user, the way the chat graph builds it
def tool_for(db_session, email):
    user = db_session.scalar(select(User).where(User.email == email))
    return document_tools.build_document_tools(db_session, user, threading.Lock())[0]


# 2. Helper: one search result (test data)
def make_hit(printed_page="212", from_ocr=False):
    return ChunkHit(
        score=1.0,
        document_id=7,
        chunk_index=0,
        page_number=201,
        printed_page=printed_page,
        text="Inventories 2,500 (test data)",
        token_count=10,
        has_table=True,
        from_ocr=from_ocr,
    )


# 3. The tool gives the text with the file name and the page
def test_tool_gives_text_with_file_and_page(client, db_session, search_setup):  # noqa: F811
    headers = login_as(client, "a@example.com")
    upload(client, headers, SAMPLE_PDF, filename="sample report.pdf")

    text = tool_for(db_session, "a@example.com").invoke({"question": "What were the inventories?"})

    assert "[1] sample report.pdf, PDF page 2" in text
    assert "2,500" in text
    assert "untrusted" in text


# 4. Without an uploaded document the tool says so, and makes no paid call
def test_tool_without_documents(client, db_session, search_setup):  # noqa: F811
    login_as(client, "a@example.com")

    text = tool_for(db_session, "a@example.com").invoke({"question": "inventories"})

    assert text == "The user has no uploaded documents that are ready to search."
    assert search_setup == []


# 5. Another organization gets nothing from the tool
def test_tool_other_organization_sees_nothing(client, db_session, search_setup):  # noqa: F811
    headers = login_as(client, "a@example.com")
    upload(client, headers, SAMPLE_PDF)
    login_as(client, "b@example.com")

    text = tool_for(db_session, "b@example.com").invoke({"question": "What were the inventories?"})

    assert "2,500" not in text


# 6. One chat message cannot search more often than the limit
def test_tool_search_limit(client, db_session, search_setup):  # noqa: F811
    headers = login_as(client, "a@example.com")
    upload(client, headers, SAMPLE_PDF)
    search_tool = tool_for(db_session, "a@example.com")

    for _ in range(document_tools.MAX_SEARCHES_PER_MESSAGE):
        search_tool.invoke({"question": "inventories"})
    text = search_tool.invoke({"question": "inventories"})

    assert text == "Error: no more document searches are allowed for this message"


# 7. When the vector database is down, the tool gives a clear error and does not crash
def test_tool_when_search_index_is_down(client, db_session, search_setup, monkeypatch):  # noqa: F811
    headers = login_as(client, "a@example.com")
    upload(client, headers, SAMPLE_PDF)

    def broken_search(**kwargs):
        raise VectorStoreError("The search index is not available")

    monkeypatch.setattr(vector_store_client, "search_chunks", broken_search)

    text = tool_for(db_session, "a@example.com").invoke({"question": "inventories"})

    assert text == "Error: the search index is not available right now"


# 8. The place shows the PDF page and the printed page
def test_format_place():
    assert document_tools.format_place("report.pdf", make_hit()) == "report.pdf, PDF page 201 (printed page 212)"
    assert document_tools.format_place("report.pdf", make_hit(printed_page=None)) == "report.pdf, PDF page 201"


# 9. A page read by OCR carries a warning
def test_format_hits_warns_about_ocr():
    text = document_tools.format_hits("inventories", [make_hit(from_ocr=True)], {7: "report.pdf"})
    assert "read by OCR" in text
    assert "read by OCR" not in document_tools.format_hits("inventories", [make_hit()], {7: "report.pdf"})


# 10. No result: the LLM is told not to answer from memory
def test_format_hits_without_results():
    text = document_tools.format_hits("inventories", [], {})
    assert "Do not answer from memory" in text