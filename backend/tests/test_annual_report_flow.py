# Tests for the whole flow of reading an annual report: document -> pages -> LLM -> checks -> save.
# Everything outside is FAKE (test data): the market data, the search, the page text and the LLM.
from datetime import date
from decimal import Decimal

import pytest

from app.integrations import market_data_client, vector_store_client
from app.integrations.market_data_client import FinancialValue
from app.models.user import User
from app.repositories import annual_report_repository, document_repository
from app.services import annual_report_service, llm_service, search_service
from app.services.annual_report_service import AnnualReportError, AnnualReportPermissionError
from tests.test_annual_report_repository import make_owner
from tests.test_annual_report_service import SAMPLE_PAGE, SampleHit
from tests.test_companies import fake_market

FY26 = date(2026, 3, 31)

PROFIT_PAGE = "\n".join([
    "(All amounts in Rs. lakhs, unless otherwise stated)",
    "Revenue from operations | 26 | 2,61,158.73 | 2,27,013.73",
    "Exceptional items - impact of new labour codes | 28 | 1,187.74 | -",
])

BALANCE_ANSWER = (
    '{"is_right_page": true, "unit": "lakhs", "period_end": "2026-03-31", '
    '"anchor_quote": "1,64,829.56", "anchor_line": "Total assets (A+B) | 1,64,829.56 | 1,52,474.65", '
    '"numbers": ['
    '{"item": "trade_payables_small", "quote": "1,369.83", "line": "- Total outstanding dues of micro and small enterprises | 21 | 1,369.83 | 640.39"}, '
    '{"item": "trade_payables_other", "quote": "19,808.89", "line": "- Total outstanding dues other than micro and small enterprises | 21 | 19,808.89 | 6,640.00"}, '
    '{"item": "supplier_acceptances", "quote": "13,783.05", "line": "(iii) Supplier\'s acceptances | 20 | 13,783.05 | 21,767.27"}, '
    '{"item": "long_term_borrowings", "quote": null, "line": null}]}'
)
PROFIT_ANSWER = (
    '{"is_right_page": true, "unit": "lakhs", "period_end": "2026-03-31", '
    '"anchor_quote": "2,61,158.73", "anchor_line": "Revenue from operations | 26 | 2,61,158.73 | 2,27,013.73", '
    '"numbers": [{"item": "exceptional_items", "quote": "1,187.74", '
    '"line": "Exceptional items - impact of new labour codes | 28 | 1,187.74 | -"}]}'
)
WRONG_PAGE_ANSWER = (
    '{"is_right_page": false, "unit": null, "period_end": null, "anchor_quote": null, '
    '"anchor_line": null, "numbers": []}'
)


# 1. Everything outside the app, faked. Pages: 252 is a note, 201 the balance sheet,
#    202 the profit and loss. "llm_calls" counts the paid calls.
@pytest.fixture
def fake_report(monkeypatch, fake_market):
    def values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("26115873000")),
            FinancialValue("balance", "total_assets", FY26, Decimal("16483000000")),
        ]

    def search(db, user, question, document_ids=None):
        if "balance sheet" in question:
            return [SampleHit(252), SampleHit(201)]
        return [SampleHit(202), SampleHit(116)]

    page_texts = {201: SAMPLE_PAGE, 202: PROFIT_PAGE, 252: "Note 40: a table of something else"}
    state = {"llm_calls": 0, "page_requests": []}

    def page_text(organization_id, document_id, page_number):
        state["page_requests"].append((organization_id, document_id, page_number))
        return page_texts.get(page_number, "")

    def ask(db, user, messages, purpose, max_output_tokens=None):
        state["llm_calls"] += 1
        question = messages[1][1]
        if "Total assets (A+B)" in question:
            return BALANCE_ANSWER
        if "Revenue from operations |" in question:
            return PROFIT_ANSWER
        return WRONG_PAGE_ANSWER

    monkeypatch.setattr(market_data_client, "get_financial_values", values)
    monkeypatch.setattr(search_service, "search_documents", search)
    monkeypatch.setattr(vector_store_client, "get_page_text", page_text)
    monkeypatch.setattr(llm_service, "ask_llm", ask)
    return state


# 2. Helper: an organization with a user, the company and a document that is ready
def ready_owner(db, name: str):
    owner = make_owner(db, name)
    document = document_repository.get_document(db, owner[0], owner[3])
    document_repository.mark_ready(db, document, page_count=270, empty_pages=[], ocr_pages=[], chunk_count=666)
    db.commit()
    return owner, db.get(User, owner[1])


# 3. The whole flow: the note page is refused, the two right pages are read and saved
def test_read_annual_report_saves_the_checked_numbers(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    result = annual_report_service.read_annual_report(db_session, user, "sample", owner[3])

    assert result.ticker == "SAMPLE"
    # the pages that were tried, with the reason for the refused one
    notes = [(note.group, note.page_number, note.accepted) for note in result.pages]
    assert notes == [("balance sheet", 252, False), ("balance sheet", 201, True), ("profit and loss", 202, True)]
    assert "not the balance sheet" in result.pages[0].reason
    # page 116 was never read: the first good page ends the search of a group
    assert fake_report["llm_calls"] == 3

    saved = annual_report_repository.get_values(db_session, owner[0], owner[2])
    by_item = {value.item: value for value in saved}
    assert sorted(by_item) == [
        "exceptional_items", "payables", "supplier_acceptances",
        "trade_payables_other", "trade_payables_small",
    ]
    # trade payables: 1,369.83 + 19,808.89 lakhs, added in code
    assert by_item["payables"].value == Decimal("2117872000")
    assert by_item["payables"].quote == "1,369.83 + 19,808.89"
    assert by_item["payables"].page_number == 201
    assert by_item["exceptional_items"].value == Decimal("118774000")
    assert by_item["exceptional_items"].page_number == 202
    assert by_item["payables"].created_by == owner[1]
    assert by_item["payables"].document_id == owner[3]


# 4. The pages are always asked for with the organization of the user
def test_pages_are_read_inside_the_users_organization(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert {(organization, document) for organization, document, _ in fake_report["page_requests"]} == {
        (owner[0], owner[3])
    }


# 5. A document of another organization is "not found", and nothing is paid for
def test_document_of_another_organization_is_not_found(db_session, fake_report):
    first, _ = ready_owner(db_session, "Org A")
    _, other_user = ready_owner(db_session, "Org B")

    with pytest.raises(AnnualReportError, match="Document not found"):
        annual_report_service.read_annual_report(db_session, other_user, "SAMPLE", first[3])

    assert fake_report["llm_calls"] == 0


# 6. A document that is still being processed is refused before any paid call
def test_document_that_is_not_ready_is_refused(db_session, fake_report):
    owner = make_owner(db_session, "Org A")
    user = db_session.get(User, owner[1])

    with pytest.raises(AnnualReportError, match="not ready"):
        annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert fake_report["llm_calls"] == 0


# 7. The anchor does not match (the report of another company): nothing is saved
def test_nothing_is_saved_when_the_anchor_does_not_match(db_session, fake_report, monkeypatch):
    def other_company(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("500000000")),
            FinancialValue("balance", "total_assets", FY26, Decimal("900000000")),
        ]

    monkeypatch.setattr(market_data_client, "get_financial_values", other_company)
    owner, user = ready_owner(db_session, "Org A")

    result = annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert result.values == []
    assert all(note.accepted is False for note in result.pages)
    assert any("does not match" in note.reason for note in result.pages)
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


# 8. Helper: a second user in the same organization (test data)
def add_member(db, organization_id: int, email: str, role: str) -> User:
    user = User(
        organization_id=organization_id, email=email, hashed_password="not-a-real-hash",
        full_name="Second User (test data)", role=role,
    )
    db.add(user)
    db.commit()
    return user


# 9. Numbers that are there may only be replaced or deleted by their owner or an admin
def test_only_the_owner_or_an_admin_may_change_the_numbers(db_session, fake_report):
    owner, first_user = ready_owner(db_session, "Org A")
    # make_owner creates an admin; this test needs a plain member as the owner
    first_user.role = "member"
    db_session.commit()
    annual_report_service.read_annual_report(db_session, first_user, "SAMPLE", owner[3])
    calls_before = fake_report["llm_calls"]

    member = add_member(db_session, owner[0], "member@example.com", "member")
    admin = add_member(db_session, owner[0], "admin@example.com", "admin")

    # another member: refused, and before any paid call
    with pytest.raises(AnnualReportPermissionError):
        annual_report_service.read_annual_report(db_session, member, "SAMPLE", owner[3])
    with pytest.raises(AnnualReportPermissionError):
        annual_report_service.delete_annual_report_values(db_session, member, "SAMPLE")
    assert fake_report["llm_calls"] == calls_before
    assert len(annual_report_repository.get_values(db_session, owner[0], owner[2])) == 5

    # the owner may read again, the admin may delete
    annual_report_service.read_annual_report(db_session, first_user, "SAMPLE", owner[3])
    assert annual_report_service.delete_annual_report_values(db_session, admin, "SAMPLE") is True
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


# 10. Reading again replaces the numbers: never two rows for the same item and year
def test_reading_again_replaces_the_numbers(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])
    annual_report_service.read_annual_report(db_session, user, "SAMPLE", owner[3])

    assert len(annual_report_repository.get_values(db_session, owner[0], owner[2])) == 5


# 11. Deleting for a company we have never seen, or with nothing saved, says so
def test_delete_when_nothing_is_there(db_session, fake_report):
    owner, user = ready_owner(db_session, "Org A")

    assert annual_report_service.delete_annual_report_values(db_session, user, "NEVERSEEN") is False
    assert annual_report_service.delete_annual_report_values(db_session, user, "SAMPLE") is False


# A company whose market statements are in another currency than its share price, and
# no uploaded file: the summary would leave the numbers out, so nothing is paid.
def in_two_currencies(monkeypatch):
    profile_of = market_data_client.get_company_profile

    def usd_profile(ticker):
        profile = profile_of(ticker)
        profile.financial_currency = "USD"
        return profile

    monkeypatch.setattr(market_data_client, "get_company_profile", usd_profile)


def test_two_currencies_without_a_file_cost_nothing(db_session, fake_report, monkeypatch):
    in_two_currencies(monkeypatch)
    owner, user = ready_owner(db_session, "Org A")

    with pytest.raises(AnnualReportError) as error:
        annual_report_service.read_annual_report(db_session, user, "sample", owner[3])

    assert str(error.value) == annual_report_service.TWO_CURRENCIES_NEED_FILE
    assert "Upload the company's financial Excel file first" in str(error.value)
    # no search, no page, no LLM call
    assert fake_report["llm_calls"] == 0
    assert fake_report["page_requests"] == []
    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []


def test_two_currencies_with_a_file_are_read(db_session, fake_report, monkeypatch):
    from app.repositories import financial_upload_repository

    in_two_currencies(monkeypatch)
    owner, user = ready_owner(db_session, "Org A")
    # the file is in the currency of the share price, like the annual report
    financial_upload_repository.save_upload(
        db_session,
        organization_id=owner[0],
        company_id=owner[2],
        uploaded_by=owner[1],
        filename="sample.xlsx",
        file_hash="0" * 64,
        company_name_in_file="Sample",
        source="Screener Excel (uploaded)",
        values=[
            FinancialValue("income", "revenue", FY26, Decimal("26115873000")),
            FinancialValue("balance", "total_assets", FY26, Decimal("16483000000")),
        ],
    )
    db_session.commit()

    result = annual_report_service.read_annual_report(db_session, user, "sample", owner[3])

    assert fake_report["llm_calls"] == 3
    assert "payables" in [value.item for value in result.values]

