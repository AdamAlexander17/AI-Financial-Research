# 1. Imports
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Financial upload table: one row for every financial file a user uploads.
#    It belongs to one organization. No other organization may ever see it.
class FinancialUpload(Base):
    __tablename__ = "financial_uploads"

    # 2a. one file per company in one organization: a new upload replaces the old one
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "company_id", name="uq_financial_uploads_organization_company"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # 2b. the file: we keep its name and hash, not the file itself
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64))

    # 2c. the company name written inside the file, shown to the user as a check
    company_name_in_file: Mapped[str] = mapped_column(String(255))

    # 2d. where the numbers come from, for example "Screener Excel (uploaded)"
    source: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )