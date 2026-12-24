# 1. Imports
from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Uploaded financial record table: one number from one uploaded file.
#    Same columns as financial_records, so the ratio code can read both.
class UploadedFinancialRecord(Base):
    __tablename__ = "uploaded_financial_records"

    # 2a. one number per item and year in one upload
    __table_args__ = (
        UniqueConstraint(
            "upload_id", "statement", "item", "period_end",
            name="uq_uploaded_financial_records_item",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # 2b. the upload this number belongs to; deleting the upload deletes its numbers
    upload_id: Mapped[int] = mapped_column(
        ForeignKey("financial_uploads.id", ondelete="CASCADE"), index=True
    )

    statement: Mapped[str] = mapped_column(String(20))
    item: Mapped[str] = mapped_column(String(50))
    period_end: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 4))