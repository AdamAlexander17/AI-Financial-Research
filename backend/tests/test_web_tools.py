# Tests for the web search chat tool. Sample data only: no LLM call, no network.
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.integrations import llm_client
from app.models.web_search import WebSearch
from tests.conftest import TestSessionLocal
from tests.test_chat import login_as
from tests.test_web_search_service import fake_search_web


# 1. Helper: a FAKE LLM (tests only) that asks for the given searches, then answers "done"
def fake_llm_with_searches(monkeypatch, searches):
    calls = []

    def fake_generate(messages, tools=None):
        calls.append(list(messages))
        if len(calls) == 1:
            tool_calls = []
            for number, args in enumerate(searches):
                tool_calls.append({"name": "search_web", "args": args, "id": f"call_{number}"})
            message = AIMessage(content="", tool_calls=tool_calls)
        else:
            message = AIMessage(content="done")
        return llm_client.LLMResult(
            text=message.content,
            input_tokens=10,
            output_tokens=5,
            model="fake-model",
            message=message,
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    return calls


# 2. The chat can search the web: numbered results with link and date, and the search is recorded
def test_chat_uses_web_search(client, fake_search_web, monkeypatch):
    calls = fake_llm_with_searches(
        monkeypatch, [{"query": "sample company news", "topic": "news"}]
    )
    headers = login_as(client, "a@example.com")

    response = client.post("/chat", json={"message": "Any news on Sample?"}, headers=headers)

    assert response.json()["answer"] == "done"
    text = calls[1][-1].content
    assert "[1] Sample (test data)" in text
    assert "Link: https://example.com" in text
    assert "Published: date unknown" in text
    assert "untrusted" in text
    assert "Source: Tavily web search" in text

    db = TestSessionLocal()
    assert db.query(WebSearch).count() == 1
    db.close()


# 3. One message cannot search more than three times
def test_search_cap_per_message(client, fake_search_web, monkeypatch):
    searches = [{"query": f"sample {number}"} for number in range(5)]
    calls = fake_llm_with_searches(monkeypatch, searches)
    headers = login_as(client, "a@example.com")

    client.post("/chat", json={"message": "Search a lot"}, headers=headers)

    answers = [message.content for message in calls[1][-5:]]
    refused = "Error: no more web searches are allowed for this message"
    assert answers.count(refused) == 2
    assert fake_search_web["calls"] == 3


# 4. A used-up limit goes back to the LLM as text, and no search is made
def test_limit_error_goes_to_llm(client, fake_search_web, monkeypatch):
    monkeypatch.setattr(settings, "web_search_daily_limit", 0)
    calls = fake_llm_with_searches(monkeypatch, [{"query": "sample"}])
    headers = login_as(client, "a@example.com")

    client.post("/chat", json={"message": "news?"}, headers=headers)

    assert calls[1][-1].content == "Error: The daily web search limit is used up"
    assert fake_search_web["calls"] == 0