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
    # the country of the company as the market data states it ("India"). It is used
    # for the web search of the industry section of a report. Empty when not known.
    country: Mapped[str | None] = mapped_column(String(100))
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    price_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # the shares of the class behind this ticker only
    shares_outstanding: Mapped[int | None] = mapped_column(BigInteger)
    # the shares of every class and every listing of the company, counted in shares of
    # this ticker, as the market data states them (Alphabet: three classes). For a
    # company with one class it is the same number as shares_outstanding.
    shares_all_classes: Mapped[int | None] = mapped_column(BigInteger)
    week52_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    week52_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    # the currency of the financial statements; it can differ from the price currency
    financial_currency: Mapped[str | None] = mapped_column(String(10))
    # Only when the statements are in another currency than the share price:
    # how many units of the price currency one unit of the statement currency is
    # (Infosys: 1 USD = 93.495 INR), fetched together with the price. Empty when the
    # two currencies are the same, or when no rate could be fetched.
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    exchange_rate_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exchange_rate_source: Mapped[str | None] = mapped_column(String(50))
    # the P/E of the last twelve months as the market data itself states it: the
    # yardstick for a P/E calculated on a converted EPS. Never shown as our own number.
    market_trailing_pe: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    # the revenue of the last twelve months as the market data itself states it, in the
    # currency it labels the statements with: used to check that label. Never shown.
    market_trailing_revenue: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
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