# Tests for the link between an uploaded document and a company.
# Everything outside is FAKE (test data): the market data, the embeddings and the LLM.
# The PDFs are small sample files built in memory: no real document.
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, text, update

from app.integrations import market_data_client, vector_store_client
from app.integrations.market_data_client import MarketDataError
from app.integrations.vector_store_client import VectorStoreError
from app.models.document import Document
from app.models.user import User
from app.repositories import annual_report_repository, document_repository
from app.services import annual_report_service, document_company_service, llm_service
from tests.conftest import TestSessionLocal
from tests.test_annual_report_flow import WRONG_PAGE_ANSWER, fake_report, ready_owner
from tests.test_annual_report_repository import make_owner
from tests.test_chat import login_as
from tests.test_companies import fake_market
from tests.test_documents import upload, uploads
from tests.test_pdf_service import LONG_TEXT, make_pdf

# The fake market data calls every company "Sample Company (test data)".
COMPANY_NAME = "Sample Company (test data)"

# A sample report that names the company on its first page, and one that does not
NAMED_PDF = make_pdf([f"Annual report of {COMPANY_NAME} for the sample year", LONG_TEXT])
OTHER_PDF = make_pdf(["Annual report of Another Company for the sample year", LONG_TEXT])


# 1. Helper: upload a sample report and return its id
def upload_report(client, headers, data=NAMED_PDF) -> int:
    response = upload(client, headers, data)
    assert response.status_code == 202
    return response.json()["id"]


#    Helper: link a document to a ticker through the route
def link(client, headers, document_id: int, ticker: str = "SAMPLE"):
    return client.put(
        f"/documents/{document_id}/company", json={"ticker": ticker}, headers=headers
    )


#    Helper: the company id saved with a document, read straight from the database
def saved_company_id(document_id: int):
    with TestSessionLocal() as db:
        return db.get(Document, document_id).company_id


# 2. A new document is about no company yet
def test_new_document_has_no_company(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")

    body = upload(client, headers, NAMED_PDF).json()

    assert body["company_id"] is None
    assert body["company_ticker"] is None


# 3. Link by hand: the answer, the single document and the list all show the company
def test_link_document_to_company(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    response = link(client, headers, document_id)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == document_id
    assert body["company_ticker"] == "SAMPLE"
    assert body["company_id"] == saved_company_id(document_id)
    assert body["company_id"] is not None

    one = client.get(f"/documents/{document_id}", headers=headers).json()
    assert one["company_ticker"] == "SAMPLE"
    listed = client.get("/documents", headers=headers).json()
    assert [(item["id"], item["company_ticker"]) for item in listed] == [(document_id, "SAMPLE")]


# 4. The ticker may be typed in small letters and with spaces around it
def test_ticker_is_tidied(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    response = link(client, headers, document_id, "  sample ")

    assert response.status_code == 200
    assert response.json()["company_ticker"] == "SAMPLE"


# 5. No link without login, and an unknown document is "not found"
def test_link_needs_login_and_a_real_document(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    assert client.put(f"/documents/{document_id}/company", json={"ticker": "SAMPLE"}).status_code == 401
    assert client.delete(f"/documents/{document_id}/company").status_code == 401
    assert link(client, headers, 999).status_code == 404
    assert client.delete("/documents/999/company", headers=headers).status_code == 404
    assert saved_company_id(document_id) is None


# 6. Another organization cannot link or unlink the document: it is "not found" for them
def test_link_other_organization(client, uploads, fake_market):
    headers_a = login_as(client, "a@example.com")
    document_id = upload_report(client, headers_a)
    headers_b = login_as(client, "b@example.com")

    assert link(client, headers_b, document_id).status_code == 404
    assert saved_company_id(document_id) is None

    assert link(client, headers_a, document_id).status_code == 200
    assert client.delete(f"/documents/{document_id}/company", headers=headers_b).status_code == 404
    assert saved_company_id(document_id) is not None
    # the other organization does not see the document or its company in its list
    assert client.get("/documents", headers=headers_b).json() == []


# 7. An unknown ticker: "Company not found", and the document stays without a company
def test_link_unknown_ticker(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    response = link(client, headers, document_id, "NOPE")

    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"
    assert saved_company_id(document_id) is None


# 8. A ticker that is empty or far too long is refused before anything is looked up
def test_link_bad_ticker(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    assert link(client, headers, document_id, "").status_code == 422
    assert link(client, headers, document_id, "X" * 21).status_code == 422
    assert client.put(f"/documents/{document_id}/company", json={}, headers=headers).status_code == 422
    assert saved_company_id(document_id) is None


# 9. A document that does not name the company is not linked to it:
#    a wrong link would put the text of another company into a report
def test_document_must_name_the_company(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers, OTHER_PDF)

    response = link(client, headers, document_id)

    assert response.status_code == 400
    assert response.json()["detail"] == (
        f"The first 10 pages of the document do not name {COMPANY_NAME}, "
        "so it was not linked to this company"
    )
    assert saved_company_id(document_id) is None


# 10. The name is looked for on the first 10 pages only: on page 10 it counts, on page 11 not
def test_name_is_looked_for_on_the_first_pages(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    filler = [f"Sample page {number} of the report" for number in range(1, 10)]
    on_page_10 = upload_report(client, headers, make_pdf(filler + [f"Report of {COMPANY_NAME}"]))
    on_page_11 = upload_report(
        client, headers, make_pdf(filler + ["One more sample page", f"Report of {COMPANY_NAME}"])
    )

    assert link(client, headers, on_page_10).status_code == 200
    assert link(client, headers, on_page_11).status_code == 400
    assert saved_company_id(on_page_11) is None


# 11. The legal ending of the name does not matter: "Sample Works Limited" is found
#     in a report that prints "SAMPLE WORKS LTD"
def test_name_without_its_legal_ending(client, uploads, fake_market, monkeypatch):
    real_profile = market_data_client.get_company_profile

    def profile_with_ending(ticker):
        profile = real_profile(ticker)
        profile.name = "Sample Works Limited"
        return profile

    monkeypatch.setattr(market_data_client, "get_company_profile", profile_with_ending)
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers, make_pdf(["SAMPLE WORKS LTD annual report", LONG_TEXT]))

    assert link(client, headers, document_id).status_code == 200


# 12. A document that is still being read, or that failed, cannot be linked
def test_document_must_be_ready(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    for status in ["processing", "failed"]:
        with TestSessionLocal() as db:
            db.execute(update(Document).values(status=status))
            db.commit()
        response = link(client, headers, document_id)
        assert response.status_code == 400
        assert response.json()["detail"] == "The document is not ready yet"
    assert saved_company_id(document_id) is None


# 13. A member who did not upload the document cannot link or unlink it, an admin can
def test_link_only_by_uploader_or_admin(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)
    assert link(client, headers, document_id).status_code == 200

    # the uploader becomes a plain member, and the document belongs to someone else
    with TestSessionLocal() as db:
        login_as(client, "b@example.com")
        other_user = db.scalar(select(User).where(User.email == "b@example.com"))
        db.execute(update(User).where(User.email == "a@example.com").values(role="member"))
        db.execute(update(Document).values(uploaded_by=other_user.id))
        db.commit()
    linked_to = saved_company_id(document_id)

    response = link(client, headers, document_id, "OTHER")
    assert response.status_code == 403
    assert "uploaded the document or an admin" in response.json()["detail"]
    assert client.delete(f"/documents/{document_id}/company", headers=headers).status_code == 403
    assert saved_company_id(document_id) == linked_to

    # as an admin the same user may do both
    with TestSessionLocal() as db:
        db.execute(update(User).where(User.email == "a@example.com").values(role="admin"))
        db.commit()
    assert link(client, headers, document_id, "OTHER").json()["company_ticker"] == "OTHER"
    assert client.delete(f"/documents/{document_id}/company", headers=headers).status_code == 200


# 14. Linking again replaces the company
def test_link_again_replaces_the_company(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)
    first = link(client, headers, document_id, "SAMPLE").json()

    second = link(client, headers, document_id, "OTHER").json()

    assert second["company_ticker"] == "OTHER"
    assert second["company_id"] != first["company_id"]
    assert saved_company_id(document_id) == second["company_id"]


# 15. Unlink: the company is gone, the document itself stays
def test_unlink_document(client, uploads, fake_market):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)
    link(client, headers, document_id)

    response = client.delete(f"/documents/{document_id}/company", headers=headers)

    assert response.status_code == 200
    assert response.json()["company_id"] is None
    assert response.json()["company_ticker"] is None
    assert saved_company_id(document_id) is None
    assert client.get(f"/documents/{document_id}", headers=headers).json()["status"] == "ready"
    # taking away a link that is not there is not an error
    assert client.delete(f"/documents/{document_id}/company", headers=headers).status_code == 200


# 16. The search index is down: the pages cannot be read, so nothing is linked
def test_link_when_search_index_is_down(client, uploads, fake_market, monkeypatch):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    def broken_pages_text(organization_id, document_id, first_page, last_page):
        raise VectorStoreError("The pages could not be read")

    monkeypatch.setattr(vector_store_client, "get_pages_text", broken_pages_text)

    response = link(client, headers, document_id)

    assert response.status_code == 503
    assert "Nothing was changed" in response.json()["detail"]
    assert saved_company_id(document_id) is None


# 17. The market data is down: a clear answer, and nothing is linked
def test_link_when_market_data_is_down(client, uploads, fake_market, monkeypatch):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)

    def broken_profile(ticker):
        raise MarketDataError("Yahoo is down (test)")

    monkeypatch.setattr(market_data_client, "get_company_profile", broken_profile)

    response = link(client, headers, document_id)

    assert response.status_code == 502
    assert response.json()["detail"] == "Market data is unavailable right now"
    assert saved_company_id(document_id) is None


# 18. The pages are read inside the user's own organization only
def test_name_pages_are_read_inside_the_organization(client, uploads, fake_market, monkeypatch):
    headers = login_as(client, "a@example.com")
    document_id = upload_report(client, headers)
    asked = []
    real_pages_text = vector_store_client.get_pages_text

    def watching_pages_text(organization_id, document_id, first_page, last_page):
        asked.append((organization_id, document_id, first_page, last_page))
        return real_pages_text(organization_id, document_id, first_page, last_page)

    monkeypatch.setattr(vector_store_client, "get_pages_text", watching_pages_text)

    assert link(client, headers, document_id).status_code == 200

    # the sample report has 2 pages: only those are asked for, in one request, with
    # organization 1
    assert asked == [(1, document_id, 1, 2)]


# 19. The documents a report may take text from: linked to the company, ready,
#     of this organization only, newest first
def test_documents_of_company(db_session):
    organization_id, user_id, company_id, first_id = make_owner(db_session, "Org A")
    other_organization, _, _, other_document = make_owner(db_session, "Org B")
    _, _, other_company, _ = make_owner(db_session, "Org C", ticker="OTHER")

    #  a: linked and ready, b: linked and ready (newer), c: linked but still being read,
    #  d: ready but not linked, e: ready and linked to another company
    documents = {"a": document_repository.get_document(db_session, organization_id, first_id)}
    for name in ["b", "c", "d", "e"]:
        documents[name] = document_repository.create_document(
            db_session, organization_id, user_id, f"{name}.pdf", f"hash-{name}", 1000
        )
    for name in ["a", "b", "d", "e"]:
        document_repository.mark_ready(
            db_session, documents[name], page_count=5, empty_pages=[], ocr_pages=[], chunk_count=9
        )
    for name in ["a", "b", "c"]:
        document_repository.set_company(db_session, documents[name], company_id)
    document_repository.set_company(db_session, documents["e"], other_company)
    #  the document of the other organization is linked to the same company
    theirs = document_repository.get_document(db_session, other_organization, other_document)
    document_repository.mark_ready(
        db_session, theirs, page_count=5, empty_pages=[], ocr_pages=[], chunk_count=9
    )
    document_repository.set_company(db_session, theirs, company_id)
    db_session.commit()

    found = document_company_service.documents_of_company(db_session, organization_id, company_id)

    assert [document.filename for document in found] == ["b.pdf", "annual-report.pdf"]
    #  and the other organization gets its own document only
    found = document_company_service.documents_of_company(db_session, other_organization, company_id)
    assert [document.id for document in found] == [other_document]


# 20. The ticker of a document's company: None without a link
def test_company_ticker(db_session):
    organization_id, _, company_id, document_id = make_owner(db_session, "Org A")
    document = document_repository.get_document(db_session, organization_id, document_id)

    assert document_company_service.company_ticker(db_session, document) is None

    document_repository.set_company(db_session, document, company_id)
    assert document_company_service.company_ticker(db_session, document) == "SAMPLE"


# 21. The annual report reader proved numbers of the company on the pages of the
#     document: the empty link is filled
def test_reader_links_the_document(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")
    document = document_repository.get_document(db_session, owner[0], owner[3])
    assert document.company_id is None

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert result.values
    db_session.expire_all()
    assert document_repository.get_document(db_session, owner[0], owner[3]).company_id == owner[2]


# 22. The reader never changes a link that is already there
def test_reader_keeps_an_existing_link(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")
    _, _, other_company, _ = make_owner(db_session, "Org B", ticker="OTHER")
    document = document_repository.get_document(db_session, owner[0], owner[3])
    document_repository.set_company(db_session, document, other_company)
    db_session.commit()

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert result.values
    db_session.expire_all()
    assert document_repository.get_document(db_session, owner[0], owner[3]).company_id == other_company


# 23. The reader proved nothing (every page was refused): the document is not linked
def test_reader_without_numbers_does_not_link(db_session, fake_report, monkeypatch):
    owner, user = ready_owner(db_session, "Org A")

    def refuse_every_page(db, user, messages, purpose, max_output_tokens=None):
        return WRONG_PAGE_ANSWER

    monkeypatch.setattr(llm_service, "ask_llm", refuse_every_page)

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert result.values == []
    db_session.expire_all()
    assert document_repository.get_document(db_session, owner[0], owner[3]).company_id is None


# 24. Deleting the numbers of the annual report keeps the link: the PDF is still
#     the report of that company
def test_deleting_the_numbers_keeps_the_link(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert annual_report_service.delete_annual_report_values(db_session, user, "SAMPLE") is True

    db_session.expire_all()
    assert document_repository.get_document(db_session, owner[0], owner[3]).company_id == owner[2]


# 25. The migration fills the link of documents that numbers were read from before
#     the link existed. The same statement is run here on sample rows.
def load_fill_statement() -> str:
    path = (
        Path(__file__).parent.parent
        / "alembic" / "versions" / "e3959b721109_add_company_id_to_documents.py"
    )
    spec = importlib.util.spec_from_file_location("link_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FILL_FROM_VALUES


def save_sample_value(db, organization_id, company_id, document_id, user_id, item):
    annual_report_repository.save_value(
        db, organization_id=organization_id, company_id=company_id, document_id=document_id,
        created_by=user_id, item=item, period_end=date(2026, 3, 31), value=Decimal("100"),
        page_number=1, quote="100", unit="rupees",
    )


def test_migration_fills_the_link_from_the_saved_numbers(db_session):
    organization_id, user_id, company_id, one_company = make_owner(db_session, "Org A")
    _, _, other_company, _ = make_owner(db_session, "Org B", ticker="OTHER")
    two_companies = document_repository.create_document(
        db_session, organization_id, user_id, "two.pdf", "hash-two", 1000
    ).id
    no_numbers = document_repository.create_document(
        db_session, organization_id, user_id, "none.pdf", "hash-none", 1000
    ).id
    #  one document with numbers of one company (two of them), one with numbers of two
    save_sample_value(db_session, organization_id, company_id, one_company, user_id, "payables")
    save_sample_value(db_session, organization_id, company_id, one_company, user_id, "exceptional_items")
    save_sample_value(db_session, organization_id, company_id, two_companies, user_id, "supplier_acceptances")
    save_sample_value(db_session, organization_id, other_company, two_companies, user_id, "payables")
    db_session.commit()

    db_session.execute(text(load_fill_statement()))
    db_session.commit()

    assert saved_company_id(one_company) == company_id
    #  numbers of two companies: nobody can tell which one the document is about
    assert saved_company_id(two_companies) is None
    assert saved_company_id(no_numbers) is None


# 26. The fill stays inside one organization: numbers that one organization saved never
#     decide what a document of another organization is about. The app writes no such
#     row (the reader only takes a document of the user's own organization); the
#     statement does not rely on that.
def test_migration_fill_stays_inside_the_organization(db_session):
    organization_id, user_id, company_id, _ = make_owner(db_session, "Org A")
    _, _, _, their_document = make_owner(db_session, "Org B", ticker="OTHER")
    save_sample_value(db_session, organization_id, company_id, their_document, user_id, "payables")
    db_session.commit()

    db_session.execute(text(load_fill_statement()))
    db_session.commit()

    assert saved_company_id(their_document) is None
