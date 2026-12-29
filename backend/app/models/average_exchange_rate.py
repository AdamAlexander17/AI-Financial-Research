# 1. Imports
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Average exchange rate table: one row = the average rate of one year between two
#    currencies, for example "1 USD = 84.54 INR on average in the year ended 2025-03-31".
#    The average of a past year never changes, so a rate is fetched once and kept.
#    This is public market data: it belongs to no organization.
class AverageExchangeRate(Base):
    __tablename__ = "average_exchange_rates"
    # the same year of the same pair is saved only once
    __table_args__ = (
        UniqueConstraint("from_currency", "to_currency", "period_end"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_currency: Mapped[str] = mapped_column(String(10))
    to_currency: Mapped[str] = mapped_column(String(10))
    # the last day of the year the average is for; the year starts one year before it
    period_end: Mapped[date] = mapped_column(Date)
    # how many units of to_currency one unit of from_currency was, on average
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 10))
    source: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
