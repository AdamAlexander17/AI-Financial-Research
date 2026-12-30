# 1. Imports
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Document table: one row for every file a user uploads.
#    A document belongs to one organization. No other organization may ever see it.
class Document(Base):
    __tablename__ = "documents"

    # 2a. the same file can be stored only once per organization
    __table_args__ = (
        UniqueConstraint("organization_id", "file_hash", name="uq_documents_organization_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # the company this document is about, for example the company whose annual report
    # it is. Empty until somebody says so (see document_company_service). The report
    # takes the text of its business overview only from documents linked to its company.
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), index=True)

    # 2b. the file
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64))
    file_size: Mapped[int] = mapped_column(Integer)

    # 2c. reading the file takes time, so it has a status: processing, ready or failed
    status: Mapped[str] = mapped_column(String(20), index=True)
    error_message: Mapped[str | None] = mapped_column(String(300))

    # 2d. what we found in the file; empty until the status is "ready"
    page_count: Mapped[int | None] = mapped_column(Integer)
    empty_pages: Mapped[list | None] = mapped_column(JSON)
    ocr_pages: Mapped[list | None] = mapped_column(JSON)

    # how many chunks of this document are in the vector database
    chunk_count: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))