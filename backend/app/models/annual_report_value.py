# 1. Imports
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Annual report value table: one number read from an uploaded annual report.
#    It belongs to one organization. No other organization may ever see it.
class AnnualReportValue(Base):
    __tablename__ = "annual_report_values"

    # 2a. one number per item and year for one company in one organization:
    #     reading the report again replaces the old number
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "company_id", "item", "period_end",
            name="uq_annual_report_values_item",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)

    # 2b. the PDF the number was read from; deleting the PDF deletes its numbers
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # 2c. the number itself, in rupees, like every other number we save
    item: Mapped[str] = mapped_column(String(50))
    period_end: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 4))

    # 2d. the proof: where the number stands in the PDF.
    #     page_number is the page of the PDF file, counted from 1.
    #     quote is the number exactly as printed, for example "21,178.72".
    #     unit is the unit printed on that page, for example "lakhs".
    page_number: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(String(50))
    unit: Mapped[str] = mapped_column(String(20))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )