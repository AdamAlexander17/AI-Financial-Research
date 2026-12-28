# 1. Imports
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Company table: one row for every company we have looked up
class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    exchange: Mapped[str | None] = mapped_column(String(20))
    currency: Mapped[str | None] = mapped_column(String(10))
    sector: Mapped[str | None] = mapped_column(String(100))
    industry: Mapped[str | None] = mapped_column(String(100))
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    price_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shares_outstanding: Mapped[int | None] = mapped_column(BigInteger)
    week52_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    week52_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    # the currency of the financial statements; it can differ from the price currency
    financial_currency: Mapped[str | None] = mapped_column(String(10))
    # equity per share as the market data states it
    book_value_per_share: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    source: Mapped[str] = mapped_column(String(50))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    financials_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )