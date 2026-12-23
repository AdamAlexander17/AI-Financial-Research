# Tests for the peer and estimate chat tools. Sample data only: no LLM call, no network.
from langchain_core.messages import AIMessage

from app.integrations import llm_client
from tests.test_chat import login_as
from tests.test_companies import fake_market
from tests.test_estimates import fake_history
from tests.test_peer_service import fake_peers


# 1. The chat can call the peer tool and the estimates tool
def test_chat_uses_peer_and_estimate_tools(client, fake_history, fake_peers, monkeypatch):
    calls = []

    def fake_generate(messages, tools=None):
        calls.append(list(messages))
        if len(calls) == 1:
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": "get_peer_comparison", "args": {"ticker": "SAMPLE"}, "id": "call_1"},
                    {"name": "get_company_estimates", "args": {"ticker": "SAMPLE"}, "id": "call_2"},
                ],
            )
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
    headers = login_as(client, "a@example.com")

    response = client.post("/chat", json={"message": "Compare SAMPLE"}, headers=headers)

    assert response.json()["answer"] == "done"
    peers, estimates = calls[1][-2], calls[1][-1]
    assert "Peers chosen by: auto, method: same industry, similar size" in peers.content
    assert "Peer: Sample Company (test data) (PEERA)" in peers.content
    assert "Peer median: P/E" in peers.content
    assert "share prices fetched at" in peers.content
    assert "debt to equity ratio" in peers.content
    assert "Estimated year ends 2027-03-31" in estimates.content
    assert "base (median growth and median margin of the history)" in estimates.content
    assert "Not a price target" in estimates.content
    # the source and the fetch time have their own line
    assert "Source of the history and the price:" in estimates.content
    assert "fetched at" in estimates.content
    assert "fetched at None" not in estimates.content