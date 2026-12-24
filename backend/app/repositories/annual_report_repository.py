# 1. Imports
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.annual_report_value import AnnualReportValue


# 2. All numbers read from annual reports for one company in one organization,
#    newest year first. The organization is always part of the question:
#    this is the isolation rule.
def get_values(db: Session, organization_id: int, company_id: int) -> list[AnnualReportValue]:
    rows = db.scalars(
        select(AnnualReportValue)
        .where(
            AnnualReportValue.organization_id == organization_id,
            AnnualReportValue.company_id == company_id,
        )
        .order_by(AnnualReportValue.period_end.desc(), AnnualReportValue.item)
    ).all()
    return list(rows)


# 3. Save one number. An older number for the same item and year is replaced,
#    so reading a report a second time never leaves two answers.
def save_value(
    db: Session,
    organization_id: int,
    company_id: int,
    document_id: int,
    created_by: int,
    item: str,
    period_end: date,
    value: Decimal,
    page_number: int,
    quote: str,
    unit: str,
) -> AnnualReportValue:
    # 3a. remove the old number for this item and year, if there is one
    db.execute(
        delete(AnnualReportValue).where(
            AnnualReportValue.organization_id == organization_id,
            AnnualReportValue.company_id == company_id,
            AnnualReportValue.item == item,
            AnnualReportValue.period_end == period_end,
        )
    )

    # 3b. add the new one, with its proof (page, quote, unit)
    row = AnnualReportValue(
        organization_id=organization_id,
        company_id=company_id,
        document_id=document_id,
        created_by=created_by,
        item=item,
        period_end=period_end,
        value=value,
        page_number=page_number,
        quote=quote,
        unit=unit,
    )
    db.add(row)
    db.flush()
    return row


# 4. Delete all annual report numbers of one company in one organization.
#    Returns True when there was something to delete.
def delete_values(db: Session, organization_id: int, company_id: int) -> bool:
    result = db.execute(
        delete(AnnualReportValue).where(
            AnnualReportValue.organization_id == organization_id,
            AnnualReportValue.company_id == company_id,
        )
    )
    db.flush()
    return result.rowcount > 0