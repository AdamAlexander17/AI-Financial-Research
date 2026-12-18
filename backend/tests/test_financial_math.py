# 1. Imports
from decimal import Decimal

import pytest

from app.services import financial_math_service
from app.tools import financial_tools


# 2. Service: percentage change
def test_percentage_change_increase():
    result = financial_math_service.percentage_change(Decimal("100"), Decimal("125"))
    assert result == Decimal("25.00")


def test_percentage_change_decrease():
    result = financial_math_service.percentage_change(Decimal("200"), Decimal("150"))
    assert result == Decimal("-25.00")


def test_percentage_change_from_negative_value():
    result = financial_math_service.percentage_change(Decimal("-100"), Decimal("-50"))
    assert result == Decimal("50.00")


def test_percentage_change_zero_old_value():
    with pytest.raises(financial_math_service.CalculationError):
        financial_math_service.percentage_change(Decimal("0"), Decimal("50"))


# 3. Service: profit margin
def test_profit_margin():
    result = financial_math_service.profit_margin(Decimal("25"), Decimal("200"))
    assert result == Decimal("12.50")


# 4. Tools: the same ones the LLM will call
def test_tool_percentage_change():
    result = financial_tools.calculate_percentage_change.invoke(
        {"old_value": 4.2, "new_value": 5.1}
    )
    assert result == "21.43%"


def test_tool_returns_error_text_instead_of_crashing():
    result = financial_tools.calculate_profit_margin.invoke(
        {"profit": 10, "revenue": 0}
    )
    assert result.startswith("Error:")