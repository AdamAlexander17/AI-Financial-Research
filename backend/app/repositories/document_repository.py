# 1. Imports
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document

# 2. The three states of a document
STATUS_PROCESSING = "processing"
STATUS_READY = "ready"
STATUS_FAILED = "failed"


# 3. Save a new document. It starts as "processing".
def create_document(
    db: Session,
    organization_id: int,
    uploaded_by: int,
    filename: str,
    file_hash: str,
    file_size: int,
) -> Document:
    document = Document(
        organization_id=organization_id,
        uploaded_by=uploaded_by,
        filename=filename,
        file_hash=file_hash,
        file_size=file_size,
        status=STATUS_PROCESSING,
    )
    db.add(document)
    db.flush()
    return document


# 4. One document of an organization, by its id.
#    The organization is always part of the question, so a document of another
#    organization is simply "not found".
def get_document(db: Session, organization_id: int, document_id: int) -> Document | None:
    return db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == organization_id,
        )
    )


# 5. The document of an organization that has this file hash (the same file uploaded before)
def get_by_hash(db: Session, organization_id: int, file_hash: str) -> Document | None:
    return db.scalar(
        select(Document).where(
            Document.organization_id == organization_id,
            Document.file_hash == file_hash,
        )
    )


# 6. All documents of an organization, newest first
def list_documents(db: Session, organization_id: int) -> list[Document]:
    rows = db.scalars(
        select(Document)
        .where(Document.organization_id == organization_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
    )
    return list(rows)


# 7. One document by its id only.
#    Only for the background job, which got the id from our own code and has no user.
#    Never use this for a request from a user: use get_document.
def get_document_for_job(db: Session, document_id: int) -> Document | None:
    return db.get(Document, document_id)


# 8. The file was read and indexed: store what we found
def mark_ready(
    db: Session,
    document: Document,
    page_count: int,
    empty_pages: list[int],
    ocr_pages: list[int],
    chunk_count: int,
) -> None:
    document.status = STATUS_READY
    document.error_message = None
    document.page_count = page_count
    document.empty_pages = empty_pages
    document.ocr_pages = ocr_pages
    document.chunk_count = chunk_count
    document.processed_at = datetime.now(timezone.utc)
    db.flush()

# 9. The file could not be read: store the reason
def mark_failed(db: Session, document: Document, error_message: str) -> None:
    document.status = STATUS_FAILED
    document.error_message = error_message[:300]
    document.processed_at = datetime.now(timezone.utc)
    db.flush()


# 10. Start again with a document that failed before (the user uploads the file again)
def mark_processing(db: Session, document: Document) -> None:
    document.status = STATUS_PROCESSING
    document.error_message = None
    document.processed_at = None
    db.flush()



# 11. All documents that are marked as "being read" (used when the server starts)
def list_processing(db: Session) -> list[Document]:
    query = select(Document).where(Document.status == STATUS_PROCESSING)
    return list(db.scalars(query))


# 12. Remove the row of a document
def delete_document(db: Session, document: Document) -> None:
    db.delete(document)
    db.flush()


# 13. Say which company a document is about. None takes the link away.
def set_company(db: Session, document: Document, company_id: int | None) -> None:
    document.company_id = company_id
    db.flush()


# 14. The documents of an organization that are about one company and ready to
#     search, newest first. The organization is always part of the question.
def list_company_documents(db: Session, organization_id: int, company_id: int) -> list[Document]:
    rows = db.scalars(
        select(Document)
        .where(
            Document.organization_id == organization_id,
            Document.company_id == company_id,
            Document.status == STATUS_READY,
        )
        .order_by(Document.created_at.desc(), Document.id.desc())
    )
    return list(rows)
