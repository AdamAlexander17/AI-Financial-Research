# 1. Imports
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.shareholding_row import ShareholdingRow


# 2. All shareholding rows of one company in one organization: the newest date first,
#    and inside one date in the order the report prints them.
#    The organization is always part of the question: this is the isolation rule.
def get_rows(db: Session, organization_id: int, company_id: int) -> list[ShareholdingRow]:
    rows = db.scalars(
        select(ShareholdingRow)
        .where(
            ShareholdingRow.organization_id == organization_id,
            ShareholdingRow.company_id == company_id,
        )
        .order_by(ShareholdingRow.period_end.desc(), ShareholdingRow.position)
    ).all()
    return list(rows)


# 3. Save the table of one date. An older table for the same date is replaced, so
#    reading a report a second time never leaves two tables.
#    rows: the rows in printed order; each one has category, percent, quote and shares
def save_table(
    db: Session,
    organization_id: int,
    company_id: int,
    document_id: int,
    created_by: int,
    period_end: date,
    page_number: int,
    rows: list,
) -> list[ShareholdingRow]:
    # 3a. remove the old table of this date, if there is one
    db.execute(
        delete(ShareholdingRow).where(
            ShareholdingRow.organization_id == organization_id,
            ShareholdingRow.company_id == company_id,
            ShareholdingRow.period_end == period_end,
        )
    )

    # 3b. add the new rows, each with its place in the table and its proof
    saved = []
    for position, row in enumerate(rows):
        saved_row = ShareholdingRow(
            organization_id=organization_id,
            company_id=company_id,
            document_id=document_id,
            created_by=created_by,
            period_end=period_end,
            position=position,
            category=row.category,
            percent=row.percent,
            shares=row.shares,
            page_number=page_number,
            quote=row.quote,
        )
        db.add(saved_row)
        saved.append(saved_row)
    db.flush()
    return saved


# 4. Delete all shareholding rows of one company in one organization.
#    Returns True when there was something to delete.
def delete_rows(db: Session, organization_id: int, company_id: int) -> bool:
    result = db.execute(
        delete(ShareholdingRow).where(
            ShareholdingRow.organization_id == organization_id,
            ShareholdingRow.company_id == company_id,
        )
    )
    db.flush()
    return result.rowcount > 0
