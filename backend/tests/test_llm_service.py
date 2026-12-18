# This file contains tests for the LLM service layer, specifically for the ask_llm function.
# It includes tests for successful LLM calls and budget enforcement.
# It uses a fake LLM for testing to avoid real API calls.   
from decimal import Decimal

import pytest

from app.core.config import settings
from app.integrations import llm_client
from app.repositories import llm_usage_repository
from app.services import llm_service, usage_service
from tests.test_usage import create_test_user


# 2. FAKE LLM (tests only): this runs instead of a real OpenAI call
def fake_generate(messages, tools=None):
    return llm_client.LLMResult(
        text="fake answer",
        input_tokens=1000,
        output_tokens=500,
        model="fake-model",
    )


# 3. Successful call: the answer is returned and the usage is recorded
def test_ask_llm_returns_text_and_records_usage(db_session, monkeypatch):
    monkeypatch.setattr(llm_client, "generate", fake_generate)
    monkeypatch.setattr(settings, "llm_input_price_per_million", Decimal("1.00"))
    monkeypatch.setattr(settings, "llm_output_price_per_million", Decimal("2.00"))
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))
    user = create_test_user(db_session)

    answer = llm_service.ask_llm(db_session, user, [("human", "hello")], "chat")

    assert answer == "fake answer"
    assert llm_usage_repository.get_total_cost(db_session) == Decimal("0.002")


# 4. Budget used up: the LLM must not be called at all
def test_ask_llm_blocked_when_budget_exceeded(db_session, monkeypatch):
    calls = []

    def fake_generate_counting(messages, tools=None):
        calls.append(messages)
        return fake_generate(messages)

    monkeypatch.setattr(llm_client, "generate", fake_generate_counting)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))
    user = create_test_user(db_session)

    with pytest.raises(usage_service.BudgetExceededError):
        llm_service.ask_llm(db_session, user, [("human", "hello")], "chat")

    assert calls == []