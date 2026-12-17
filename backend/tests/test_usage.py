# 1. Imports
from decimal import Decimal

import pytest

from app.core.config import settings
from app.repositories import llm_usage_repository, organization_repository, user_repository
from app.services import usage_service


# 2. Helper: ek nakli organization aur user banao (sirf tests ke liye)
def create_test_user(db):
    organization = organization_repository.create_organization(db, "Test Company")
    user = user_repository.create_user(
        db,
        organization_id=organization.id,
        email="test@example.com",
        hashed_password="not-a-real-hash",
        full_name="Test User",
        role="admin",
    )
    db.commit()
    return user


# 3. Cost ka ganit
def test_calculate_cost():
    cost = usage_service.calculate_cost(
        input_tokens=1000,
        output_tokens=500,
        input_price_per_million=Decimal("1.00"),
        output_price_per_million=Decimal("2.00"),
    )
    assert cost == Decimal("0.002")


def test_calculate_cost_zero_tokens():
    cost = usage_service.calculate_cost(0, 0, Decimal("1.00"), Decimal("2.00"))
    assert cost == Decimal("0")


# 4. Usage save hona
def test_record_usage_saves_row(db_session, monkeypatch):
    monkeypatch.setattr(settings, "llm_input_price_per_million", Decimal("1.00"))
    monkeypatch.setattr(settings, "llm_output_price_per_million", Decimal("2.00"))
    user = create_test_user(db_session)

    usage = usage_service.record_usage(
        db_session,
        user=user,
        model="test-model",
        purpose="chat",
        input_tokens=1000,
        output_tokens=500,
    )

    assert usage.cost_usd == Decimal("0.002")
    assert usage.organization_id == user.organization_id
    assert llm_usage_repository.get_total_cost(db_session) == Decimal("0.002")


# 5. Budget cap
def test_check_budget_passes_when_no_usage(db_session, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))
    usage_service.check_budget(db_session)


def test_check_budget_blocks_when_limit_reached(db_session, monkeypatch):
    monkeypatch.setattr(settings, "llm_input_price_per_million", Decimal("1.00"))
    monkeypatch.setattr(settings, "llm_output_price_per_million", Decimal("2.00"))
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0.001"))
    user = create_test_user(db_session)
    usage_service.record_usage(db_session, user, "test-model", "chat", 1000, 500)

    with pytest.raises(usage_service.BudgetExceededError):
        usage_service.check_budget(db_session)