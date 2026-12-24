# Tests for the table of numbers read from an annual report.
# Sample rows only (test data): no PDF, no LLM, no network.
from datetime import date, datetime, timezone
from decimal import Decimal

from app.integrations.market_data_client import CompanyProfile
from app.models.organization import Organization
from app.models.user import User
from app.repositories import annual_report_repository, company_repository, document_repository

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)


# 1. Helper: one organization with one user, one company and one document (test data)
def make_owner(db, name: str, ticker: str = "SAMPLE"):
    organization = Organization(name=name)
    db.add(organization)
    db.flush()
    user = User(
        organization_id=organization.id,
        email=f"{name.lower().replace(' ', '')}@example.com",
        hashed_password="not-a-real-hash",
        full_name="Sample User (test data)",
        role="admin",
    )
    db.add(user)
    db.flush()

    company = company_repository.get_company_by_ticker(db, ticker)
    if company is None:
        now = datetime.now(timezone.utc)
        company = company_repository.save_company(
            db,
            CompanyProfile(
                ticker=ticker, name="Sample Company (test data)", exchange="TEST",
                currency="INR", sector=None, industry=None, price=Decimal("50"),
                price_time=now, shares_outstanding=20, week52_high=None, week52_low=None,
                source="Test data", fetched_at=now,
            ),
        )
    document = document_repository.create_document(
        db, organization.id, user.id, "annual-report.pdf", f"hash-of-{name}", 1000
    )
    db.commit()
    return organization.id, user.id, company.id, document.id


# 2. Helper: save one sample number
def save(db, owner, item="trade_payables", period_end=FY26, value="2117872000", quote="21,178.72"):
    organization_id, user_id, company_id, document_id = owner
    return annual_report_repository.save_value(
        db, organization_id, company_id, document_id, user_id,
        item=item, period_end=period_end, value=Decimal(value),
        page_number=201, quote=quote, unit="lakhs",
    )


# 3. A saved number comes back with its proof: page, quote and unit
def test_saved_value_keeps_its_proof(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner)
    db_session.commit()

    values = annual_report_repository.get_values(db_session, owner[0], owner[2])

    assert len(values) == 1
    assert values[0].item == "trade_payables"
    assert values[0].value == Decimal("2117872000")
    assert values[0].page_number == 201
    assert values[0].quote == "21,178.72"
    assert values[0].unit == "lakhs"
    assert values[0].document_id == owner[3]


# 4. Saving the same item and year again replaces the old number: never two answers
def test_saving_again_replaces_the_old_number(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, value="100")
    save(db_session, owner, value="200", quote="2.00")
    db_session.commit()

    values = annual_report_repository.get_values(db_session, owner[0], owner[2])

    assert [value.value for value in values] == [Decimal("200")]
    assert values[0].quote == "2.00"


# 5. Another item or another year is a new row; the newest year comes first
def test_other_item_and_other_year_are_kept(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, period_end=FY25, value="728039000")
    save(db_session, owner, period_end=FY26)
    save(db_session, owner, item="supplier_acceptances", value="1378305000")
    db_session.commit()

    values = annual_report_repository.get_values(db_session, owner[0], owner[2])

    assert [(value.item, value.period_end) for value in values] == [
        ("supplier_acceptances", FY26),
        ("trade_payables", FY26),
        ("trade_payables", FY25),
    ]


# 6. Two organizations read the same company: each sees and replaces only its own number
def test_values_are_separated_by_organization(db_session):
    first = make_owner(db_session, "Org A")
    second = make_owner(db_session, "Org B")
    save(db_session, first, value="100")
    save(db_session, second, value="999")
    db_session.commit()

    assert [v.value for v in annual_report_repository.get_values(db_session, first[0], first[2])] == [Decimal("100")]
    assert [v.value for v in annual_report_repository.get_values(db_session, second[0], second[2])] == [Decimal("999")]

    # deleting for one organization leaves the other one alone
    assert annual_report_repository.delete_values(db_session, first[0], first[2]) is True
    db_session.commit()
    assert annual_report_repository.get_values(db_session, first[0], first[2]) == []
    assert len(annual_report_repository.get_values(db_session, second[0], second[2])) == 1


# 7. Deleting when nothing is there says so
def test_delete_when_nothing_is_saved(db_session):
    owner = make_owner(db_session, "Org A")

    assert annual_report_repository.delete_values(db_session, owner[0], owner[2]) is False


# 8. When the PDF is deleted, the numbers read from it go with it (no orphan numbers)
def test_deleting_the_document_deletes_its_numbers(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner)
    db_session.commit()

    document = document_repository.get_document(db_session, owner[0], owner[3])
    document_repository.delete_document(db_session, document)
    db_session.commit()

    assert annual_report_repository.get_values(db_session, owner[0], owner[2]) == []
