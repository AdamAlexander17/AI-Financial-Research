# 1. Imports
#    This file only works on lists of records. It asks no database and no outside
#    service, so every other service may import it.
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# 2. Sales in an uploaded file may differ this much from the market data
#    before we say that the two do not agree.
MAX_SALES_DIFFERENCE_PCT = Decimal("5")


# 3. One number after merging, with the place it came from
@dataclass
class MergedValue:
    item: str
    period_end: date
    value: Decimal
    source: str


# 4. Helper: one item of every year, as {period_end: value}
def values_by_year(records, item: str) -> dict[date, Decimal]:
    result = {}
    for record in records:
        if record.item == item:
            result[record.period_end] = record.value
    return result


#    The sales of every year
def sales_by_year(records) -> dict[date, Decimal]:
    return values_by_year(records, "revenue")


#    Which number do we compare the file and the market data on?
#    Sales first. For a bank the market data has no sales number, so net profit is next.
#    Returns the name for messages and the numbers of both sources.
CHECK_ITEMS = [("revenue", "Sales"), ("net_income", "Net profit")]


#    Market numbers in another currency than the file: each year is converted at the
#    average exchange rate of that year (sales and profit are earned over the whole
#    year). A year without a rate is left out: it cannot be compared.
#    rates: {year end: units of the file's currency for one unit of the market data's}
def convert_by_year(
    values: dict[date, Decimal], rates: dict[date, Decimal]
) -> dict[date, Decimal]:
    converted = {}
    for period_end, value in values.items():
        rate = rates.get(period_end)
        if rate is not None:
            converted[period_end] = value * rate
    return converted


#    rates: None when both sources are in one currency (the normal case)
def pick_check(
    uploaded, market, rates: dict[date, Decimal] | None = None
) -> tuple[str, dict[date, Decimal], dict[date, Decimal]]:
    for item, label in CHECK_ITEMS:
        file_values = values_by_year(uploaded, item)
        market_values = values_by_year(market, item)
        if rates is not None:
            market_values = convert_by_year(market_values, rates)
        # usable when both sources have at least one year in common
        if set(file_values) & set(market_values):
            return label, file_values, market_values
    # nothing in common: the caller sees two lists without a shared year
    market_sales = sales_by_year(market)
    if rates is not None:
        market_sales = convert_by_year(market_sales, rates)
    return "Sales", sales_by_year(uploaded), market_sales


# 5. Helper: do the sales of the file and of the market data agree for one year?
def sales_agree(file_value: Decimal | None, market_value: Decimal | None) -> bool:
    if file_value is None or market_value is None or market_value <= 0:
        return False
    difference = abs(file_value - market_value) / market_value * 100
    return difference <= MAX_SALES_DIFFERENCE_PCT


# 6. Merge the uploaded numbers with the market data.
#    Rule 1: a number from the file always wins. Market data never replaces it.
#    Rule 2: market data fills a gap in a year of the file only when the sales of
#            both agree (net profit when sales cannot be compared, see pick_check).
#            If they do not agree, the two may be different companies.
#    Rule 3: a year that only the market data has is kept as it is.
def merge_records(uploaded, upload_source: str, market) -> list[MergedValue]:
    label, file_sales, market_sales = pick_check(uploaded, market)

    # 6a. every number of the file goes in first
    merged = {}
    file_years = set()
    for record in uploaded:
        file_years.add(record.period_end)
        merged[(record.item, record.period_end)] = MergedValue(
            item=record.item,
            period_end=record.period_end,
            value=record.value,
            source=upload_source,
        )

    # 6b. then the market data, only where there is still a gap
    for record in market:
        key = (record.item, record.period_end)
        # rule 1: the file already has this number
        if key in merged:
            continue
        # rule 2: a year of the file is only filled when the sales agree
        if record.period_end in file_years and not sales_agree(
            file_sales.get(record.period_end), market_sales.get(record.period_end)
        ):
            continue
        merged[key] = MergedValue(
            item=record.item,
            period_end=record.period_end,
            value=record.value,
            source=record.source,
        )

    return list(merged.values())


# 7. Some items are not counted the same way by every source. Two real examples:
#    - debt: one source adds supplier's acceptances to the borrowings, the other does not
#    - receivables: one source adds work that is done but not yet billed, the other does not
#    When the file and the market data are far apart, we say so in plain words.
#    We only compare and report. We never change or "correct" a number.
CRORE = Decimal("10000000")
MAX_DEBT_DIFFERENCE_PCT = Decimal("5")


#    Helper: the newest year in which one item differs, as (year, file value, market value).
#    None when the two sources agree or have no year in common.
def newest_difference(uploaded, market, item: str) -> tuple[date, Decimal, Decimal] | None:
    file_values = values_by_year(uploaded, item)
    market_values = values_by_year(market, item)

    # newest year first
    for period_end in sorted(set(file_values) & set(market_values), reverse=True):
        file_value = file_values[period_end]
        market_value = market_values[period_end]

        # the larger of the two is the base, so a value of zero cannot break the maths
        base = max(abs(file_value), abs(market_value))
        if base == 0:
            continue
        if abs(file_value - market_value) / base * 100 > MAX_DEBT_DIFFERENCE_PCT:
            return period_end, file_value, market_value
    return None


#    Helper: the debt of every year, as {period_end: value}
def debt_by_year(records) -> dict[date, Decimal]:
    result = {}
    for record in records:
        if record.item == "total_debt":
            result[record.period_end] = record.value
    return result


#    The usual reason for a debt difference is supplier's acceptances: bills of suppliers
#    that a bank has paid for the company. One source counts them as debt, the other
#    does not. When the annual report gave us that number, we can test the reason:
#    market debt + acceptances must be the file's debt (1% is allowed for rounding).
#    Returns the proven sentence, or None when there is no number or it does not fit.
MAX_EXPLAINED_DIFFERENCE_PCT = Decimal("1")


def acceptances_explanation(period_end, file_value, market_value, annual_values) -> str | None:
    for value in annual_values:
        if value.item != "supplier_acceptances" or value.period_end != period_end:
            continue
        if file_value == 0:
            return None
        difference = abs(market_value + value.value - file_value) / abs(file_value) * 100
        if difference > MAX_EXPLAINED_DIFFERENCE_PCT:
            return None
        return (
            f"The annual report (page {value.page_number}) shows supplier's acceptances of "
            f"{value.value / CRORE:.2f} crore. The file counts them as debt, market data "
            f"does not: {market_value / CRORE:.2f} + {value.value / CRORE:.2f} = "
            f"{(market_value + value.value) / CRORE:.2f} crore."
        )
    return None


#    One note for the newest year in which the two sources disagree; no note when they agree.
#    annual_values: the numbers read from the organization's annual report (may be empty)
def debt_notes(uploaded, market, annual_values=()) -> list[str]:
    found = newest_difference(uploaded, market, "total_debt")
    if found is None:
        return []
    period_end, file_value, market_value = found

    # with a proven reason the note names it; without one it stays general
    explanation = acceptances_explanation(period_end, file_value, market_value, annual_values)
    if explanation is not None:
        return [
            f"Debt for the year ended {period_end}: the file says "
            f"{file_value / CRORE:.2f} crore, market data says {market_value / CRORE:.2f} crore. "
            f"{explanation} So debt to equity and ROCE here "
            "differ from the peer table, which uses market data."
        ]
    return [
        f"Debt for the year ended {period_end}: the file says "
        f"{file_value / CRORE:.2f} crore, market data says {market_value / CRORE:.2f} crore. "
        "The two sources define debt differently, so debt to equity and ROCE here "
        "differ from the peer table, which uses market data."
    ]


#    The same for receivables: they decide the debtor days
def receivables_notes(uploaded, market) -> list[str]:
    found = newest_difference(uploaded, market, "receivables")
    if found is None:
        return []
    period_end, file_value, market_value = found
    return [
        f"Receivables for the year ended {period_end}: the file says "
        f"{file_value / CRORE:.2f} crore, market data says {market_value / CRORE:.2f} crore. "
        "The two sources define receivables differently (for example, work that is done "
        "but not yet billed may be included), so debtor days here use the file's figure."
    ]


# 8. The upload route warns once when the sales of the file and of the market data are
#    far apart. That warning must not get lost, so every summary repeats it as a note.
#    rates: the average rate of each year, when the market data is in another currency
#    than the file (see convert_by_year); None in the normal case
def sales_notes(uploaded, market, rates: dict[date, Decimal] | None = None) -> list[str]:
    label, file_sales, market_sales = pick_check(uploaded, market, rates)

    # the years that both sources have
    common = set(file_sales) & set(market_sales)
    if not common:
        return ["The uploaded file could not be checked against market data: no year in common."]

    # count the years that are too far apart
    different = 0
    for period_end in common:
        if not sales_agree(file_sales[period_end], market_sales[period_end]):
            different += 1
    if different == 0:
        return []

    return [
        f"{label}: the uploaded file differs from market data by more than "
        f"{MAX_SALES_DIFFERENCE_PCT}% in {different} of {len(common)} years. "
        "The file may belong to another company or use another unit than Rs. crore. "
        "Treat the yearly numbers with care."
    ]
