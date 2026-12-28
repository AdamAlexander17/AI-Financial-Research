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

    def fake_generate(messages, tools=None, max_tokens=None):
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
    # the LLM is told which numbers the table is built from
    assert "Yearly numbers behind the ratios: Test data" in peers.content
    assert "Every company in this table uses market data" in peers.content
    assert "debt to equity ratio" in peers.content
    assert "Estimated year ends 2027-03-31" in estimates.content
    assert "base (median of growth in the history and of margin in the last 3 years)" in estimates.content
    assert "Not a price target" in estimates.content
    # the source and the fetch time have their own line
    assert "Source of the price: Test data, fetched at" in estimates.content
    assert "Source of the history: Test data" in estimates.content
    assert "fetched at" in estimates.content
    assert "fetched at None" not in estimates.content


# 2. Money is written in the unit people read: crore for rupees, million for the rest.
#    The conversion is code, so the LLM never divides a number itself.
def test_money_is_written_in_crore_or_million():
    from decimal import Decimal

    from app.tools.company_tools import money

    assert money(Decimal("24972023580"), "INR") == "2,497.20 crore"
    assert money(Decimal("391035000000"), "USD") == "391,035.00 million"
    # a missing amount stays "None": never zero
    assert money(None, "INR") == "None"


# 3. The estimates text names the source of the peer growth and carries the unit note
def test_estimates_text_names_the_peer_growth_source(client, fake_history, fake_peers):
    from app.services import valuation_service
    from app.tools.company_tools import UNIT_NOTE, format_estimates
    from tests.conftest import TestSessionLocal
    from tests.test_chat import login_as

    login_as(client, "a@example.com")
    with TestSessionLocal() as db:
        report = valuation_service.get_estimate_report(db, "SAMPLE", 1)
        text = format_estimates(report)

    assert "Source of the peer growth in the second set: Test data (market data)" in text
    assert "except 0 peers that use a file uploaded" in text
    assert UNIT_NOTE in text
    # fake revenue 1331 rupees is far below one crore
    assert "revenue 0.00 crore" in text
