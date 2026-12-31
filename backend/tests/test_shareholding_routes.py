# Tests for the routes POST and DELETE /companies/{ticker}/shareholding, and for the
# shareholding block of GET /companies/{ticker}/summary.
# Everything outside is FAKE (test data): the market data and the stored pages.
from decimal import Decimal

from app.core.security import create_access_token
from app.integrations import vector_store_client
from app.integrations.vector_store_client import VectorStoreError
from app.repositories import shareholding_repository
from app.services import shareholding_read_service, shareholding_service
from tests.test_annual_report_flow import add_member, ready_owner
from tests.test_companies import fake_market
from tests.test_shareholding_flow import COVER_PAGE, TABLE_PAGE, fake_holding, stored
from tests.test_shareholding_service import SHARES_PAGE

URL = "/companies/SAMPLE/shareholding"


# 1. Helper: the login header of one user
def headers_of(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


# 2. No reading and no deleting without login, and no page is fetched
def test_routes_require_login(client, db_session, fake_holding):
    owner, _ = ready_owner(db_session, "Org A")

    assert client.post(URL, json={"document_id": owner[3]}).status_code == 401
    assert client.delete(URL).status_code == 401
    assert fake_holding["requests"] == []


# 3. Reading: 201, the saved table with its page, and a note for the table that was found
def test_read_returns_the_saved_table_and_the_notes(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 201
    body = response.json()
    assert body["ticker"] == "SAMPLE"
    assert body["document_id"] == owner[3]
    assert body["pages"] == [
        {"group": "shareholding pattern", "page_number": TABLE_PAGE, "accepted": True, "reason": ""}
    ]

    assert len(body["tables"]) == 1
    table = body["tables"][0]
    assert table["period_end"] == "2026-03-31"
    assert table["page_number"] == TABLE_PAGE
    assert table["document_id"] == owner[3]
    assert table["total_shares"] == 1000000
    assert [row["category"] for row in table["rows"]] == [
        "Promoter and Promoter Group", "Mutual Funds", "Foreign Portfolio Investors",
        "Individuals", "Clearing Members/House",
    ]
    first = table["rows"][0]
    assert Decimal(first["percent"]) == Decimal("50")
    assert first["quote"] == "50.00"
    assert first["shares"] == 500000
    assert fake_holding["paid_calls"] == 0


# 4. A table that fails a check: still 201, no table, and the reason in the note
def test_read_of_a_refused_table(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")
    broken = [line.replace("| 20.00", "| 21.00") for line in SHARES_PAGE]
    fake_holding["pages"][TABLE_PAGE] = stored(TABLE_PAGE, broken)

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 201
    body = response.json()
    assert body["tables"] == []
    assert body["pages"] == [{
        "group": "shareholding pattern", "page_number": TABLE_PAGE, "accepted": False,
        "reason": shareholding_service.ROWS_DO_NOT_ADD_UP,
    }]
    assert shareholding_repository.get_rows(db_session, owner[0], owner[2]) == []


# 5. The body must hold a document id
def test_read_needs_a_document_id(client, db_session, fake_holding):
    _, user = ready_owner(db_session, "Org A")

    response = client.post(URL, json={}, headers=headers_of(user.id))

    assert response.status_code == 422
    assert fake_holding["requests"] == []


# 6. A document of another organization: 400 "Document not found", nothing saved
def test_read_with_a_document_of_another_organization(client, db_session, fake_holding):
    first, _ = ready_owner(db_session, "Org A")
    second, other_user = ready_owner(db_session, "Org B")

    response = client.post(URL, json={"document_id": first[3]}, headers=headers_of(other_user.id))

    assert response.status_code == 400
    assert response.json()["detail"] == "Document not found"
    assert fake_holding["requests"] == []
    assert shareholding_repository.get_rows(db_session, second[0], second[2]) == []


# 7. An unknown company: 404
def test_read_for_an_unknown_company(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")

    response = client.post(
        "/companies/NOPE/shareholding", json={"document_id": owner[3]}, headers=headers_of(user.id)
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


# 8. A report that does not name the company: 400 with the reason
def test_read_of_a_report_of_another_company(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")
    fake_holding["pages"][1] = stored(1, ["Another Company Limited"])

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 400
    assert "does not name Sample Company" in response.json()["detail"]


# 9. Another member may not replace or delete the table: 403. An admin may.
def test_only_the_owner_or_an_admin_may_change(client, db_session, fake_holding):
    owner, first_user = ready_owner(db_session, "Org A")
    first_user.role = "member"
    db_session.commit()
    member = add_member(db_session, owner[0], "member@example.com", "member")
    admin = add_member(db_session, owner[0], "admin@example.com", "admin")
    assert client.post(URL, json={"document_id": owner[3]}, headers=headers_of(first_user.id)).status_code == 201

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(member.id))
    assert response.status_code == 403
    assert "Only the person who read this table in" in response.json()["detail"]
    assert client.delete(URL, headers=headers_of(member.id)).status_code == 403
    assert len(shareholding_repository.get_rows(db_session, owner[0], owner[2])) == 5

    assert client.delete(URL, headers=headers_of(admin.id)).status_code == 204
    assert shareholding_repository.get_rows(db_session, owner[0], owner[2]) == []


# 10. The vector store is down: 503, and the answer says that nothing was saved
def test_read_when_the_vector_store_is_down(client, db_session, fake_holding, monkeypatch):
    owner, user = ready_owner(db_session, "Org A")

    def broken(organization_id, document_id, first_page, last_page):
        raise VectorStoreError("The pages could not be read")

    monkeypatch.setattr(vector_store_client, "get_pages_pieces", broken)

    response = client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert response.status_code == 503
    assert "Nothing was saved" in response.json()["detail"]
    assert shareholding_repository.get_rows(db_session, owner[0], owner[2]) == []


# 11. Deleting: 204 when there was a table, 404 when there was none
def test_delete(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")
    client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    assert client.delete(URL, headers=headers_of(user.id)).status_code == 204
    response = client.delete(URL, headers=headers_of(user.id))
    assert response.status_code == 404
    assert response.json()["detail"] == "No shareholding pattern for this company"


# 12. The summary route shows the table to its own organization only
def test_the_summary_route_shows_the_table(client, db_session, fake_holding):
    owner, user = ready_owner(db_session, "Org A")
    _, other_user = ready_owner(db_session, "Org B")

    before = client.get("/companies/SAMPLE/summary", headers=headers_of(user.id))
    assert before.status_code == 200
    assert before.json()["shareholding"] == []

    client.post(URL, json={"document_id": owner[3]}, headers=headers_of(user.id))

    own = client.get("/companies/SAMPLE/summary", headers=headers_of(user.id)).json()["shareholding"]
    assert len(own) == 1
    assert own[0]["period_end"] == "2026-03-31"
    assert own[0]["page_number"] == TABLE_PAGE
    assert own[0]["total_shares"] == 1000000
    assert own[0]["rows"][1] == {
        "category": "Mutual Funds", "percent": "20.0000", "quote": "20.00", "shares": 200000,
    }

    other = client.get("/companies/SAMPLE/summary", headers=headers_of(other_user.id))
    assert other.json()["shareholding"] == []
