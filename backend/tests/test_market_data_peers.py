# Tests for finding peers in market_data_client.
# Written after a real run showed that no bank got any peers: the screener did not
# know the industry name, and the first failed search stopped everything.
# Nothing here calls Yahoo: the company page and the screener are replaced by fakes.

# 1. Imports
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import MarketDataError, PeerMatch


# 2. A fake company page and a fake screener (test data)
def fake_company(monkeypatch, industry: str = "Banks - Regional"):
    class FakeTicker:
        def __init__(self, ticker):
            self.info = {
                "longName": "Sample Bank Limited",
                "industry": industry,
                "sector": "Financial Services",
                "exchange": "NSI",
                "marketCap": 1000,
            }

    monkeypatch.setattr(market_data_client.yf, "Ticker", FakeTicker)


def three_peers() -> list[PeerMatch]:
    return [
        PeerMatch(ticker="ONE.NS", name="One Bank", market_cap=Decimal("900")),
        PeerMatch(ticker="TWO.NS", name="Two Bank", market_cap=Decimal("1200")),
        PeerMatch(ticker="THREE.NS", name="Three Bank", market_cap=Decimal("700")),
    ]


# 3. The industry name is written the way the screener writes it
def test_the_industry_name_is_written_for_the_screener():
    assert market_data_client.screener_industry("Banks - Regional") == "Banks\u2014Regional"
    assert market_data_client.screener_industry("Auto Parts") == "Auto Parts"
    # a short dash inside a word stays
    assert (
        market_data_client.screener_industry("Beverages - Non-Alcoholic")
        == "Beverages\u2014Non-Alcoholic"
    )


def test_a_bank_is_searched_by_the_screener_name(monkeypatch):
    fake_company(monkeypatch)
    asked = []

    def fake_screen(region, exchanges, field, value, low, high):
        asked.append((field, value))
        return three_peers()

    monkeypatch.setattr(market_data_client, "run_peer_screen", fake_screen)

    found = market_data_client.find_peers("SAMPLE.NS")

    assert asked == [("industry", "Banks\u2014Regional")]
    assert found.method == "same industry, similar size"
    assert [peer.ticker for peer in found.peers] == ["ONE.NS", "TWO.NS", "THREE.NS"]


# 4. A search that fails does not stop the wider ones
def test_a_failed_industry_search_goes_on_to_the_sector(monkeypatch):
    fake_company(monkeypatch, industry="An Industry The Screener Does Not Know")

    def fake_screen(region, exchanges, field, value, low, high):
        if field == "industry":
            raise ValueError("Invalid EQ value")
        return three_peers()

    monkeypatch.setattr(market_data_client, "run_peer_screen", fake_screen)

    found = market_data_client.find_peers("SAMPLE.NS")

    assert found.method == "same sector, wider size range"
    assert len(found.peers) == 3


# 5. Every search failed: an error, not "no peers"
def test_all_searches_failing_is_an_error(monkeypatch):
    fake_company(monkeypatch)

    def fake_screen(region, exchanges, field, value, low, high):
        raise ValueError("the screener is down")

    monkeypatch.setattr(market_data_client, "run_peer_screen", fake_screen)

    with pytest.raises(MarketDataError):
        market_data_client.find_peers("SAMPLE.NS")


# 6. Searches that work but find too few companies: no peers, and no error
def test_too_few_companies_means_no_peers(monkeypatch):
    fake_company(monkeypatch)

    def fake_screen(region, exchanges, field, value, low, high):
        return three_peers()[:1]

    monkeypatch.setattr(market_data_client, "run_peer_screen", fake_screen)

    found = market_data_client.find_peers("SAMPLE.NS")

    assert found.method == "none"
    assert found.peers == []
