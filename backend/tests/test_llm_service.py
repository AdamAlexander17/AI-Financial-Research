# This file contains tests for the LLM service layer, specifically for the ask_llm function.
# It includes tests for successful LLM calls and budget enforcement.
# It uses a fake LLM for testing to avoid real API calls.   
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.integrations import llm_client
from app.repositories import llm_usage_repository
from app.services import llm_service, usage_service
from tests.test_usage import create_test_user


# 2. FAKE LLM (tests only): this runs instead of a real OpenAI call
def fake_generate(messages, tools=None, max_tokens=None):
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

    def fake_generate_counting(messages, tools=None, max_tokens=None):
        calls.append(messages)
        return fake_generate(messages)

    monkeypatch.setattr(llm_client, "generate", fake_generate_counting)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))
    user = create_test_user(db_session)

    with pytest.raises(usage_service.BudgetExceededError):
        llm_service.ask_llm(db_session, user, [("human", "hello")], "chat")

    assert calls == []

# ---------------------------------------------------------------------------
# The output token limit, and knowing when an answer was cut off
# ---------------------------------------------------------------------------


# 5. FAKE chat model (tests only): answers with a fixed text and finish reason
class FakeChatModel:
    def __init__(self, text: str, finish_reason: str):
        self.text = text
        self.finish_reason = finish_reason

    def invoke(self, messages):
        return AIMessage(
            content=self.text,
            response_metadata={"finish_reason": self.finish_reason},
            usage_metadata={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        )


# 6. The chat model gets the normal limit, or the caller's limit when one is given
def test_chat_model_uses_the_normal_limit_by_default(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_output_tokens", 1000)
    assert llm_client.get_chat_model().max_tokens == 1000


def test_chat_model_uses_the_limit_of_the_caller(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_output_tokens", 1000)
    assert llm_client.get_chat_model(3000).max_tokens == 3000


def test_the_report_limit_is_larger_than_the_chat_limit():
    # a report section is longer than a chat answer, and the thinking counts too
    assert settings.report_max_output_tokens > settings.llm_max_output_tokens


# 7. generate passes the limit on and reports a cut-off answer
def test_generate_hands_the_limit_to_the_chat_model(monkeypatch):
    seen = []

    def fake_get_chat_model(max_tokens=None):
        seen.append(max_tokens)
        return FakeChatModel("full answer", "stop")

    monkeypatch.setattr(llm_client, "get_chat_model", fake_get_chat_model)

    llm_client.generate([("human", "hello")])
    llm_client.generate([("human", "hello")], None, 3000)
    assert seen == [None, 3000]


def test_a_finished_answer_is_not_cut_off(monkeypatch):
    monkeypatch.setattr(
        llm_client, "get_chat_model", lambda max_tokens=None: FakeChatModel("full answer", "stop")
    )
    result = llm_client.generate([("human", "hello")])

    assert result.text == "full answer"
    assert result.cut_off is False
    assert result.input_tokens == 100
    assert result.output_tokens == 50


def test_an_answer_stopped_by_the_limit_is_cut_off(monkeypatch):
    monkeypatch.setattr(
        llm_client, "get_chat_model", lambda max_tokens=None: FakeChatModel("", "length")
    )
    result = llm_client.generate([("human", "hello")])

    assert result.text == ""
    assert result.cut_off is True


# 8. call_llm passes the limit to the client and still records the usage
def test_call_llm_passes_the_output_limit_on(db_session, monkeypatch):
    seen = []

    def fake_generate_with_limit(messages, tools=None, max_tokens=None):
        seen.append(max_tokens)
        return fake_generate(messages)

    monkeypatch.setattr(llm_client, "generate", fake_generate_with_limit)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))
    user = create_test_user(db_session)

    llm_service.call_llm(db_session, user, [("human", "hello")], "chat")
    llm_service.call_llm(db_session, user, [("human", "hello")], "report", max_output_tokens=3000)

    assert seen == [None, 3000]
    assert llm_usage_repository.get_total_cost(db_session) > 0
