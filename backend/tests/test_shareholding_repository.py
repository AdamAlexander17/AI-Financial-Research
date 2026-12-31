# Tests for the table of shareholding rows.
# Sample rows only (test data): no PDF, no LLM, no network.
from datetime import date
from decimal import Decimal

from app.repositories import shareholding_repository
from app.services.shareholding_service import HoldingRow
from tests.test_annual_report_repository import make_owner

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)

ROWS = [
    HoldingRow(category="Promoters", percent=Decimal("50.00"), quote="50.00", shares=500),
    HoldingRow(category="Mutual Funds", percent=Decimal("30.00"), quote="30.00", shares=300),
    HoldingRow(category="Individuals", percent=Decimal("20.00"), quote="20.00", shares=200),
]


# 1. Helper: save one sample table for an owner (organization, user, company, document)
def save(db, owner, period_end=FY26, rows=ROWS, page_number=86):
    organization_id, user_id, company_id, document_id = owner
    return shareholding_repository.save_table(
        db, organization_id, company_id, document_id, user_id,
        period_end=period_end, page_number=page_number, rows=rows,
    )


# 2. A saved table comes back row by row, in printed order, with its proof
def test_saved_table_keeps_its_order_and_its_proof(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner)
    db_session.commit()

    rows = shareholding_repository.get_rows(db_session, owner[0], owner[2])

    assert [(row.position, row.category, row.quote, row.shares) for row in rows] == [
        (0, "Promoters", "50.00", 500), (1, "Mutual Funds", "30.00", 300), (2, "Individuals", "20.00", 200),
    ]
    assert rows[0].percent == Decimal("50")
    assert {row.page_number for row in rows} == {86}
    assert {row.period_end for row in rows} == {FY26}
    assert {row.created_by for row in rows} == {owner[1]}
    assert {row.document_id for row in rows} == {owner[3]}


# 3. A table without share counts: the count is empty, not zero
def test_a_table_without_share_counts(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, rows=[HoldingRow("Promoters", Decimal("55.03"), "55.03", None)])
    db_session.commit()

    assert shareholding_repository.get_rows(db_session, owner[0], owner[2])[0].shares is None


# 4. Saving the same date again replaces the table: no row of the old one is left
def test_saving_again_replaces_the_table_of_that_date(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner)
    save(db_session, owner, rows=ROWS[:2], page_number=90)
    db_session.commit()

    rows = shareholding_repository.get_rows(db_session, owner[0], owner[2])
    assert [row.category for row in rows] == ["Promoters", "Mutual Funds"]
    assert {row.page_number for row in rows} == {90}


# 5. Two dates live next to each other: the newest date comes first
def test_two_dates_come_back_newest_first(db_session):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, period_end=FY25, page_number=85)
    save(db_session, owner, period_end=FY26, page_number=86)
    db_session.commit()

    rows = shareholding_repository.get_rows(db_session, owner[0], owner[2])
    assert [(row.period_end, row.position) for row in rows] == [
        (FY26, 0), (FY26, 1), (FY26, 2), (FY25, 0), (FY25, 1), (FY25, 2),
    ]


# 6. An organization never sees the table of another organization, and saving or
#    deleting for one does not touch the other
def test_tables_stay_inside_their_organization(db_session):
    first = make_owner(db_session, "Org A")
    second = make_owner(db_session, "Org B")
    save(db_session, first)
    save(db_session, second, rows=ROWS[:1])
    db_session.commit()

    assert len(shareholding_repository.get_rows(db_session, first[0], first[2])) == 3
    assert len(shareholding_repository.get_rows(db_session, second[0], second[2])) == 1

    assert shareholding_repository.delete_rows(db_session, first[0], first[2]) is True
    db_session.commit()
    assert shareholding_repository.get_rows(db_session, first[0], first[2]) == []
    assert len(shareholding_repository.get_rows(db_session, second[0], second[2])) == 1


# 7. Deleting when nothing is there says so
def test_delete_when_nothing_is_there(db_session):
    owner = make_owner(db_session, "Org A")

    assert shareholding_repository.delete_rows(db_session, owner[0], owner[2]) is False
