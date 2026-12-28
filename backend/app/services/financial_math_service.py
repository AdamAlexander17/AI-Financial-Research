# This service provides financial math utilities, including percentage change and profit margin calculations, with proper rounding and error handling.
# Provides functions for financial calculations like percentage change and profit margin.
from decimal import ROUND_HALF_UP, Decimal

TWO_PLACES = Decimal("0.01")


# If calculation is not possible, this error will be raised
class CalculationError(Exception):
    pass


# Round the result to 2 decimal places
def round_two_places(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


# Percentage change: how much percent change from old value to new value
def percentage_change(old_value: Decimal, new_value: Decimal) -> Decimal:
    if old_value == 0:
        raise CalculationError("Old value is zero, percentage change is undefined")

    change = (new_value - old_value) / abs(old_value) * 100
    return round_two_places(change)


# Profit margin: what percent of revenue is profit
def profit_margin(profit: Decimal, revenue: Decimal) -> Decimal:
    if revenue == 0:
        raise CalculationError("Revenue is zero, profit margin is undefined")

    margin = profit / revenue * 100
    return round_two_places(margin)

# Write a money amount in the unit people read it in.
# Indian companies report in crore (1 crore = 10,000,000), others in millions.
# The conversion is done here, in code, so the LLM never has to divide a number itself.
CRORE = Decimal("10000000")
MILLION = Decimal("1000000")


def money(value, currency: str | None) -> str:
    if value is None:
        return "None"
    if currency == "INR":
        return f"{Decimal(value) / CRORE:,.2f} crore"
    return f"{Decimal(value) / MILLION:,.2f} million"
