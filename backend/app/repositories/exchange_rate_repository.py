# 1. Imports
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.average_exchange_rate import AverageExchangeRate


# 2. Get the saved average rates of one currency pair, as {year end: rate}
def get_average_rates(db: Session, from_currency: str, to_currency: str) -> dict[date, Decimal]:
    rows = db.scalars(
        select(AverageExchangeRate).where(
            AverageExchangeRate.from_currency == from_currency,
            AverageExchangeRate.to_currency == to_currency,
        )
    ).all()

    rates = {}
    for row in rows:
        rates[row.period_end] = row.rate
    return rates


# 3. Save average rates of one currency pair. A year that is already saved is kept
#    as it is: the average of a past year does not change.
def save_average_rates(
    db: Session,
    from_currency: str,
    to_currency: str,
    rates: dict[date, Decimal],
    source: str,
) -> None:
    saved = get_average_rates(db, from_currency, to_currency)
    for period_end, rate in rates.items():
        if period_end in saved:
            continue
        db.add(
            AverageExchangeRate(
                from_currency=from_currency,
                to_currency=to_currency,
                period_end=period_end,
                rate=rate,
                source=source,
            )
        )
    db.flush()
