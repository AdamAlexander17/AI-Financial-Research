# Provides tools for financial calculations like percentage change and profit margin.
# Basically, this file provides tools that wrap the financial math service functions for use with the LLM.
from decimal import Decimal

from langchain_core.tools import tool

from app.services import financial_math_service


# 2. Tool: percentage change
@tool
def calculate_percentage_change(old_value: float, new_value: float) -> str:
    """Calculate the percentage change from an old value to a new value.
    Use this for growth rates, for example revenue growth between two periods.
    Both values must be in the same unit."""
    try:
        result = financial_math_service.percentage_change(
            Decimal(str(old_value)), Decimal(str(new_value))
        )
    except financial_math_service.CalculationError as error:
        return f"Error: {error}"
    return f"{result}%"


# 3. Tool: profit margin
@tool
def calculate_profit_margin(profit: float, revenue: float) -> str:
    """Calculate profit margin as a percentage of revenue.
    Both values must be in the same unit and for the same period."""
    try:
        result = financial_math_service.profit_margin(
            Decimal(str(profit)), Decimal(str(revenue))
        )
    except financial_math_service.CalculationError as error:
        return f"Error: {error}"
    return f"{result}%"


# 4. List of all tools to be provided to the LLM
ALL_TOOLS = [calculate_percentage_change, calculate_profit_margin]