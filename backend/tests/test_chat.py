# 1. Imports
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.integrations import llm_client


# 2. FAKE LLM fixture (tests only): no real OpenAI call is made.
#    The messages that would go to the LLM are saved in the "calls" list.
@pytest.fixture
def fake_llm(monkeypatch):
    calls = []

    def fake_generate(messages, tools=None):
        calls.append(list(messages))
        return llm_client.LLMResult(
            text="fake answer",
            input_tokens=10,
            output_tokens=5,
            model="fake-model",
            message=AIMessage(content="fake answer"),
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    return calls


# 3. Helper: register and log in with the given email, return the auth header
def login_as(client, email):
    user = {
        "organization_name": "Test Company",
        "full_name": "Test User",
        "email": email,
        "password": "test12345",
    }
    client.post("/auth/register", json=user)
    response = client.post(
        "/auth/login", json={"email": email, "password": "test12345"}
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# 4. No chat without login
def test_chat_requires_login(client, fake_llm):
    response = client.post("/chat", json={"message": "hello"})
    assert response.status_code == 401
    assert fake_llm == []


# 5. New message: a new conversation is created
def test_chat_new_conversation(client, fake_llm):
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": "hello"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["answer"] == "fake answer"
    assert isinstance(response.json()["conversation_id"], int)


# 6. Second message: the earlier history is also sent to the LLM
def test_chat_sends_history(client, fake_llm):
    headers = login_as(client, "a@example.com")
    first = client.post("/chat", json={"message": "first question"}, headers=headers)
    conversation_id = first.json()["conversation_id"]

    client.post(
        "/chat",
        json={"message": "second question", "conversation_id": conversation_id},
        headers=headers,
    )

    second_call = fake_llm[1]
    assert [message.type for message in second_call] == ["system", "human", "ai", "human"]
    assert second_call[1].content == "first question"
    assert second_call[2].content == "fake answer"
    assert second_call[3].content == "second question"


# 7. Data isolation: a user cannot use another user's conversation
def test_chat_other_user_cannot_use_conversation(client, fake_llm):
    headers_a = login_as(client, "a@example.com")
    first = client.post("/chat", json={"message": "private"}, headers=headers_a)
    conversation_id = first.json()["conversation_id"]

    headers_b = login_as(client, "b@example.com")
    response = client.post(
        "/chat",
        json={"message": "show me", "conversation_id": conversation_id},
        headers=headers_b,
    )

    assert response.status_code == 404
    assert len(fake_llm) == 1


# 8. Budget used up: 429, and no LLM call is made
def test_chat_budget_exceeded(client, fake_llm, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": "hello"}, headers=headers)
    assert response.status_code == 429
    assert fake_llm == []


# 9. An empty message is not allowed
def test_chat_empty_message(client, fake_llm):
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": ""}, headers=headers)
    assert response.status_code == 422


# 10. Tool loop: the LLM asks for a tool, the tool runs, the result goes back to the LLM
def test_chat_uses_tool_and_sends_result_back(client, monkeypatch):
    calls = []

    def fake_generate(messages, tools=None):
        calls.append(list(messages))
        if len(calls) == 1:
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "calculate_percentage_change",
                        "args": {"old_value": 4.2, "new_value": 5.1},
                        "id": "call_1",
                    }
                ],
            )
        else:
            message = AIMessage(content="Growth was 21.43%")
        return llm_client.LLMResult(
            text=message.content,
            input_tokens=10,
            output_tokens=5,
            model="fake-model",
            message=message,
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    headers = login_as(client, "a@example.com")

    response = client.post(
        "/chat", json={"message": "Revenue went from 4.2 to 5.1"}, headers=headers
    )

    assert response.json()["answer"] == "Growth was 21.43%"
    assert len(calls) == 2
    tool_message = calls[1][-1]
    assert tool_message.type == "tool"
    assert tool_message.content == "21.43%"