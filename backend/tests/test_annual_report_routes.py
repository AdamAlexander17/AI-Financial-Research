# Tests for the routes POST and DELETE /companies/{ticker}/annual-report-values.
# Everything outside is FAKE (test data): the market data, the search, the page text and the LLM.
from decimal import Decimal

from app.core.security import create_access_token
from app.integrations import vector_store_client
from app.integrations.llm_client import LLMError
from app.integrations.vector_store_client import VectorStoreError
from app.repositories import annual_report_repository
from app.services import llm_service
from app.services.usage_service import BudgetExceededError
from tests.test_annual_report_flow import add_member, fake_report, ready_owner
from tests.test_companies import fake_market

URL = "/companies/SAMPLE/annual-report-values"


# 1. Helper: the login header of one user
def headers_of(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


# 2. No reading and no deleting without login, and nothing is paid for
def test_routes_require_login(client, db_session, fake_report):
    owner, _ = ready_owner(db_session, "Org A")

    assert client.post(URL, json={"document_id": owner[3]}).status_code == 401
    assert client.delete(URL).status_code == 401
    assert fake_report["llm_calls"] == 0


# 3. Reading: 201, every number with its page, quote and unit, and every tried page
def test_read_returns_the_saved_numbers_and_the_pages(client, db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 201
    body = response.json()
    assert body["ticker"] == "SAMPLE"
    assert body["document_id"] == owner[3]

    by_item = {value["item"]: value for value in body["values"]}
    assert Decimal(by_item["payables"]["value"]) == Decimal("2117872000")
    assert by_item["payables"]["page_number"] == 201
    assert by_item["payables"]["quote"] == "1,369.83 + 19,808.89"
    assert by_item["payables"]["unit"] == "lakhs"
    assert by_item["payables"]["period_end"] == "2026-03-31"
    assert by_item["exceptional_items"]["page_number"] == 202

    pages = [(page["group"], page["page_number"], page["accepted"]) for page in body["pages"]]
    assert pages == [("balance sheet", 252, False), ("balance sheet", 201, True), ("profit and loss", 202, True)]
    assert "not the balance sheet" in body["pages"][0]["reason"]


# 4. The body must hold a document id
def test_read_needs_a_document_id(client, db_session, fake_report):
    _, user = ready_owner(db_session, "Org A")

    response = client.post(URL, json={}, headers=headers_of(user.id))

    assert response.status_code == 422
    assert fake_report["llm_calls"] == 0


# 5. A document of another organization: 400 "Document not found", nothing paid, nothing saved
def test_read_with_a_document_of_another_organization(client, db_session, fake_report):
    first, _ = ready_owner(db_session, "Org A")
    second, other_user = ready_owner(db_session, "Org B")

    response = client.post(URL, json={"document_id": first[3]}, headers=headers_of(other_user.id))

    assert response.status_code == 400
    assert response.json()["detail"] == "Document not found"
    assert fake_report["llm_calls"] == 0
    assert annual_report_repository.get_values(db_session, second[0], second[2]) == []


# 6. An unknown company: 404
def test_read_for_an_unknown_company(client, db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    response = client.post(
        "/companies/NOPE/annual-report-values",
        json={"document_id": owner[3]},
        headers=headers_of(user.id),
    )

    assert response.status_code == 404
    assert fake_report["llm_calls"] == 0


# 7. Numbers of one member may not be replaced or deleted by another member: 403.
#    An admin may delete them.
def test_only_the_owner_or_an_admin_may_change(client, db_session, fake_report):
    owner, first_user = ready_owner(db_session, "Org A")
    # make_owner creates an admin; this test needs a plain member as the owner
    first_user.role = "member"
    db_session.commit()
    second_user = add_member(db_session, owner[0], "second@example.com", "member")
    admin = add_member(db_session, owner[0], "admin@example.com", "admin")

    assert client.post(URL, json={"document_id": owner[3]}, headers=headers_of(first_user.id)).status_code == 201
    calls_before = fake_report["llm_calls"]

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(second_user.id))
    assert response.status_code == 403
    # refused before any paid call
    assert fake_report["llm_calls"] == calls_before

    assert client.delete(URL, headers=headers_of(second_user.id)).status_code == 403
    assert len(annual_report_repository.get_values(db_session, owner[0], owner[2])) > 0

    assert client.delete(URL, headers=headers_of(admin.id)).status_code == 204
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


# 8. Deleting touches the user's own organization only
def test_delete_stays_inside_the_organization(client, db_session, fake_report):
    first, first_user = ready_owner(db_session, "Org A")
    second, second_user = ready_owner(db_session, "Org B")
    client.post(URL, json={"document_id": first[3]}, headers=headers_of(first_user.id))

    # Org B has no numbers: 404, and the numbers of Org A stay
    assert client.delete(URL, headers=headers_of(second_user.id)).status_code == 404
    assert len(annual_report_repository.get_values(db_session, first[0], first[2])) > 0

    assert client.delete(URL, headers=headers_of(first_user.id)).status_code == 204
    # a second delete finds nothing
    assert client.delete(URL, headers=headers_of(first_user.id)).status_code == 404


# 9. The budget is used up: 429, nothing saved
def test_read_when_the_budget_is_used_up(client, db_session, fake_report, monkeypatch):
    owner, user = ready_owner(db_session, "Org A")

    def no_budget(db, user, messages, purpose, max_output_tokens=None):
        raise BudgetExceededError("budget used up (test data)")

    monkeypatch.setattr(llm_service, "ask_llm", no_budget)
    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 429
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


# 10. The model is down: 502, nothing saved
def test_read_when_the_model_is_down(client, db_session, fake_report, monkeypatch):
    owner, user = ready_owner(db_session, "Org A")

    def broken(db, user, messages, purpose, max_output_tokens=None):
        raise LLMError("model down (test data)")

    monkeypatch.setattr(llm_service, "ask_llm", broken)
    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 502
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


# 11. The search index is down: 503, nothing saved
def test_read_when_the_search_index_is_down(client, db_session, fake_report, monkeypatch):
    owner, user = ready_owner(db_session, "Org A")

    def broken(organization_id, document_id, page_number):
        raise VectorStoreError("index down (test data)")

    monkeypatch.setattr(vector_store_client, "get_page_text", broken)
    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 503
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []
