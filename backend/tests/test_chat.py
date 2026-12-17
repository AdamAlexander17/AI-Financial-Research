# 1. Imports
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.integrations import llm_client


# 2. FAKE LLM fixture (sirf tests ke liye): real OpenAI call nahi hota.
#    Jo messages LLM ko jate, wo "calls" list mein save hote hain.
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


# 3. Helper: diye gaye email se register + login, auth header lautao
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


# 4. Login ke bina chat nahi
def test_chat_requires_login(client, fake_llm):
    response = client.post("/chat", json={"message": "hello"})
    assert response.status_code == 401
    assert fake_llm == []


# 5. Naya message: nayi conversation banti hai
def test_chat_new_conversation(client, fake_llm):
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": "hello"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["answer"] == "fake answer"
    assert isinstance(response.json()["conversation_id"], int)


# 6. Doosra message: LLM ko purani history bhi jati hai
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


# 7. Data isolation: doosra user kisi aur ki conversation use nahi kar sakta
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


# 8. Budget khatam: 429, aur LLM call nahi hota
def test_chat_budget_exceeded(client, fake_llm, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": "hello"}, headers=headers)
    assert response.status_code == 429
    assert fake_llm == []


# 9. Khaali message allowed nahi
def test_chat_empty_message(client, fake_llm):
    headers = login_as(client, "a@example.com")
    response = client.post("/chat", json={"message": ""}, headers=headers)
    assert response.status_code == 422


# 10. Tool loop: LLM tool maangta hai, tool chalta hai, result LLM ko wapas jata hai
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