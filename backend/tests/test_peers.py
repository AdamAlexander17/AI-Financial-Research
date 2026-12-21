# Tests for the peer search. Sample data only: Yahoo is replaced by fakes, no network.
from decimal import Decimal

import pytest

from app.integrations import market_data_client



# 1. FAKE Yahoo fixture (tests only).
#    "screens" holds what the fake screener returns: first list for try 1, second for try 2...
@pytest.fixture
def fake_yahoo(monkeypatch):
    settings = {
        "info": {
            "longName": "Sample Company (test data)",
            "exchange": "NSI",
            "industry": "Auto Parts",
            "sector": "Consumer Cyclical",
            "marketCap": 1000,
        },
        "screens": [],
        "calls": 0,
    }

    class FakeTicker:
        def __init__(self, ticker):
            self.info = settings["info"]

    def fake_screen(query, sortField=None, sortAsc=None, size=None):
        settings["calls"] += 1
        if settings["calls"] > len(settings["screens"]):
            return {"quotes": []}
        return {"quotes": settings["screens"][settings["calls"] - 1]}

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(market_data_client.yf, "screen", fake_screen)
    return settings


def quote(symbol, name, market_cap):
    return {"symbol": symbol, "longName": name, "marketCap": market_cap}


# 2. The closest companies in size are chosen, and the company itself is left out
def test_peers_closest_in_size(fake_yahoo, monkeypatch):
    monkeypatch.setattr(market_data_client, "PEER_CANDIDATES", 5)
    fake_yahoo["screens"] = [[
        quote("BIG.NS", "Big (test data)", 2900),
        quote("SAMPLE.NS", "Sample Company (test data)", 1000),
        quote("NEAR.NS", "Near (test data)", 1100),
        quote("A.NS", "A (test data)", 900),
        quote("B.NS", "B (test data)", 1300),
        quote("C.NS", "C (test data)", 600),
        quote("D.NS", "D (test data)", 1500),
    ]]

    result = market_data_client.find_peers("sample.ns")

    assert result.method == "same industry, similar size"
    tickers = [peer.ticker for peer in result.peers]
    assert sorted(tickers[:2]) == ["A.NS", "NEAR.NS"]
    assert len(tickers) == 5
    assert "SAMPLE.NS" not in tickers
    assert "BIG.NS" not in tickers
    assert result.peers[0].market_cap in (Decimal("900"), Decimal("1100"))


# 3. Too few peers of a similar size: the next, wider try is used
def test_peers_falls_back_to_wider_search(fake_yahoo):
    try_1 = [quote("A.NS", "A (test data)", 900)]
    try_2 = [
        quote("A.NS", "A (test data)", 900),
        quote("B.NS", "B (test data)", 5000),
        quote("C.NS", "C (test data)", 200),
    ]
    fake_yahoo["screens"] = [try_1, try_2]

    result = market_data_client.find_peers("SAMPLE.NS")

    assert result.method == "same industry, wider size range"
    assert len(result.peers) == 3


# 4. Nothing found in any try: an empty list, never invented peers
def test_peers_none_found(fake_yahoo):
    result = market_data_client.find_peers("SAMPLE.NS")

    assert result.method == "none"
    assert result.peers == []
    assert fake_yahoo["calls"] == 3


# 5. Unknown exchange or missing market cap: no screener call at all
def test_peers_missing_data(fake_yahoo):
    fake_yahoo["info"]["marketCap"] = None

    result = market_data_client.find_peers("SAMPLE.NS")

    assert result.method == "none"
    assert fake_yahoo["calls"] == 0


# 6. Unknown ticker
def test_peers_unknown_company(fake_yahoo):
    fake_yahoo["info"] = {}

    with pytest.raises(market_data_client.CompanyNotFoundError):
        market_data_client.find_peers("NOPE")