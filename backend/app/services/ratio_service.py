# 1. Imports
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.financial_math_service import round_two_places


# 2. The ratios of one company for one year
@dataclass
class YearRatios:
    period_end: date
    revenue: Decimal | None
    ebitda: Decimal | None
    net_income: Decimal | None
    free_cash_flow: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None


# 3. The ratios that depend on today's share price
@dataclass
class Valuation:
    market_cap: Decimal | None
    eps: Decimal | None
    eps_period_end: date | None
    pe: Decimal | None


# 4. Helpers: every one returns None when a number is missing
def add(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    if first is None or second is None:
        return None
    return first + second


def divide(top: Decimal | None, bottom: Decimal | None) -> Decimal | None:
    if top is None or bottom is None or bottom == 0:
        return None
    return round_two_places(top / bottom)


def percent(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    if part is None or whole is None or whole == 0:
        return None
    return round_two_places(part / whole * 100)


def growth(old: Decimal | None, new: Decimal | None) -> Decimal | None:
    if old is None or new is None or old <= 0:
        return None
    return round_two_places((new - old) / old * 100)


# 5. Turn the flat list of records into {period_end: {item: value}}
def group_by_period(records) -> dict[date, dict[str, Decimal]]:
    periods = {}
    for record in records:
        if record.period_end not in periods:
            periods[record.period_end] = {}
        periods[record.period_end][record.item] = record.value
    return periods


# 6. Calculate the ratios of every year, newest year first
def calculate_year_ratios(records) -> list[YearRatios]:
    periods = group_by_period(records)
    dates = sorted(periods, reverse=True)

    result = []
    for position, period_end in enumerate(dates):
        items = periods[period_end]

        # the year before this one (empty for the oldest year)
        previous = {}
        if position + 1 < len(dates):
            previous = periods[dates[position + 1]]

        revenue = items.get("revenue")
        net_income = items.get("net_income")
        ebitda = add(items.get("ebit"), items.get("depreciation"))

        result.append(
            YearRatios(
                period_end=period_end,
                revenue=revenue,
                ebitda=ebitda,
                net_income=net_income,
                # capital expenditure is a negative number in the data, so we add it
                free_cash_flow=add(
                    items.get("operating_cash_flow"), items.get("capital_expenditure")
                ),
                revenue_growth_pct=growth(previous.get("revenue"), revenue),
                ebitda_margin_pct=percent(ebitda, revenue),
                net_margin_pct=percent(net_income, revenue),
                roe_pct=percent(net_income, items.get("total_equity")),
                debt_to_equity=divide(
                    items.get("total_debt"), items.get("total_equity")
                ),
            )
        )
    return result


# 7. Calculate market cap and P/E from one price and the latest yearly EPS
def calculate_valuation(
    price: Decimal | None, shares_outstanding: int | None, records
) -> Valuation:
    market_cap = None
    if price is not None and shares_outstanding is not None:
        market_cap = round_two_places(price * shares_outstanding)

    # the newest year that has an EPS number
    eps = None
    eps_period_end = None
    periods = group_by_period(records)
    for period_end in sorted(periods, reverse=True):
        if "eps_basic" in periods[period_end]:
            eps = periods[period_end]["eps_basic"]
            eps_period_end = period_end
            break

    # P/E has no meaning when the company made a loss
    pe = None
    if eps is not None and eps > 0:
        pe = divide(price, eps)

    return Valuation(
        market_cap=market_cap, eps=eps, eps_period_end=eps_period_end, pe=pe
    )