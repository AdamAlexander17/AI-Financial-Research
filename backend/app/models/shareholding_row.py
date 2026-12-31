# 1. Imports
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Shareholding row table: one row of the shareholding pattern that was read from an
#    uploaded annual report, for example "Mutual Funds 4.03%".
#    It belongs to one organization. No other organization may ever see it.
class ShareholdingRow(Base):
    __tablename__ = "shareholding_rows"

    # 2a. one table per date for one company in one organization: reading a report
    #     again replaces the table of that date
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "company_id", "period_end", "position",
            name="uq_shareholding_rows_position",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)

    # 2b. the PDF the row was read from; deleting the PDF deletes its rows
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # 2c. the date the table is for, and the place of the row in the table (0 = first)
    period_end: Mapped[date] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer)

    # 2d. the row itself. The name of the category is kept as the report prints it:
    #     every company names its categories in its own way.
    category: Mapped[str] = mapped_column(String(200))
    percent: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    #     the number of shares; empty when the table prints percentages only
    shares: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # 2e. the proof: where the row stands in the PDF.
    #     page_number is the page of the PDF file, counted from 1.
    #     quote is the percentage exactly as printed, for example "4.03". A cell that
    #     holds only a dash or "Nil" is saved as "0".
    page_number: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(String(20))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
