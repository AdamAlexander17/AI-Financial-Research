# 1. Imports
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.integrations.market_data_client import FinancialValue
from app.models.financial_upload import FinancialUpload
from app.models.uploaded_financial_record import UploadedFinancialRecord


# 2. Find the upload of one company in one organization (None when there is none).
#    The organization is always part of the question: this is the isolation rule.
def get_upload(db: Session, organization_id: int, company_id: int) -> FinancialUpload | None:
    return db.scalar(
        select(FinancialUpload).where(
            FinancialUpload.organization_id == organization_id,
            FinancialUpload.company_id == company_id,
        )
    )


# 3. Delete the upload of one company in one organization.
#    The database deletes its numbers with it (ON DELETE CASCADE).
#    Returns True when there was something to delete.
def delete_upload(db: Session, organization_id: int, company_id: int) -> bool:
    result = db.execute(
        delete(FinancialUpload).where(
            FinancialUpload.organization_id == organization_id,
            FinancialUpload.company_id == company_id,
        )
    )
    db.flush()
    return result.rowcount > 0


# 4. Save a new upload with all its numbers. An older upload is replaced.
def save_upload(
    db: Session,
    organization_id: int,
    company_id: int,
    uploaded_by: int,
    filename: str,
    file_hash: str,
    company_name_in_file: str,
    source: str,
    values: list[FinancialValue],
) -> FinancialUpload:
    # 4a. remove the old upload first: only one per company and organization
    delete_upload(db, organization_id, company_id)

    # 4b. the row that describes the file
    upload = FinancialUpload(
        organization_id=organization_id,
        company_id=company_id,
        uploaded_by=uploaded_by,
        filename=filename,
        file_hash=file_hash,
        company_name_in_file=company_name_in_file,
        source=source,
    )
    db.add(upload)
    # flush now, so the database gives the upload its id
    db.flush()

    # 4c. one row for every number
    for value in values:
        db.add(
            UploadedFinancialRecord(
                upload_id=upload.id,
                statement=value.statement,
                item=value.item,
                period_end=value.period_end,
                value=value.value,
            )
        )
    db.flush()
    return upload


# 5. All numbers of one upload, newest period first
def get_records(db: Session, upload_id: int) -> list[UploadedFinancialRecord]:
    rows = db.scalars(
        select(UploadedFinancialRecord)
        .where(UploadedFinancialRecord.upload_id == upload_id)
        .order_by(UploadedFinancialRecord.period_end.desc(), UploadedFinancialRecord.item)
    ).all()
    return list(rows)