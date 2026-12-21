# Tests for the peer comparison. Sample data only: Yahoo is replaced by fakes, no network.
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import MarketDataError, PeerList, PeerMatch
from app.models.company_peer import CompanyPeer
from app.models.organization import Organization
from app.repositories import company_repository, peer_repository
from app.services import peer_service
from tests.test_companies import fake_market

PEERS = [
    PeerMatch("PEERA", "Peer A (test data)", Decimal("900")),
    PeerMatch("PEERB", "Peer B (test data)", Decimal("1100")),
    PeerMatch("PEERC", "Peer C (test data)", Decimal("1300")),
]


# 1. FAKE screener fixture (tests only). "calls" counts the searches.
@pytest.fixture
def fake_peers(monkeypatch):
    settings = {"peers": PEERS, "fail": False, "calls": 0}

    def fake_find_peers(ticker):
        settings["calls"] += 1
        if settings["fail"]:
            raise MarketDataError("Screener is down (test data)")
        return PeerList(method="same industry, similar size", peers=settings["peers"])

    monkeypatch.setattr(market_data_client, "find_peers", fake_find_peers)
    return settings


# 2. Helper: one organization row, because a peer list of a user needs a real organization
def make_organization(db, name):
    organization = Organization(name=name)
    db.add(organization)
    db.commit()
    return organization.id


# 3. The comparison has the company, its peers and the median
def test_peer_comparison(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")

    result = peer_service.get_peer_comparison(db_session, "sample", organization_id)

    assert result.chosen_by == "auto"
    assert result.method == "same industry, similar size"
    assert result.company.ticker == "SAMPLE"
    assert result.company.pe == Decimal("10")
    assert [peer.ticker for peer in result.peers] == ["PEERA", "PEERB", "PEERC"]
    # fake prices are 51, 52, 53 and EPS is 5, so P/E is 10.2, 10.4, 10.6
    assert result.median.pe == Decimal("10.40")
    assert result.median.net_margin_pct == Decimal("10")
    # no peer has an EBITDA margin: the median is missing, not zero
    assert result.median.ebitda_margin_pct is None
    assert result.skipped == []


# 4. The saved list is used again: no second search
def test_peer_list_is_saved(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")

    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)
    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    assert fake_peers["calls"] == 1


# 5. A list older than a week is searched again
def test_old_peer_list_is_searched_again(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")
    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    old = datetime.now(timezone.utc) - timedelta(days=8)
    for row in db_session.query(CompanyPeer).all():
        row.created_at = old
    db_session.commit()

    peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    assert fake_peers["calls"] == 2


# 6. The screener fails and nothing is saved: the company is still shown, with no peers
def test_screener_fails(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")
    fake_peers["fail"] = True

    result = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    assert result.method == "none"
    assert result.peers == []
    assert result.median.pe is None
    assert result.company.ticker == "SAMPLE"


# 7. One peer cannot be loaded: it is skipped and named, the others still work
def test_one_peer_fails(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")
    fake_peers["peers"] = PEERS + [PeerMatch("NOPE", "Gone (test data)", Decimal("1000"))]

    result = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    assert len(result.peers) == 3
    assert result.skipped == ["NOPE"]


# 8. A list chosen by one organization is used for that organization only
def test_own_list_is_private(db_session, fake_market, fake_peers):
    first_id = make_organization(db_session, "First Org (test data)")
    second_id = make_organization(db_session, "Second Org (test data)")

    # the first call saves the company and the automatic list
    peer_service.get_peer_comparison(db_session, "SAMPLE", first_id)
    company = company_repository.get_company_by_ticker(db_session, "SAMPLE")
    peer_repository.replace_peers(
        db_session, company.id, first_id, "user", "chosen by the user", PEERS[:1]
    )
    db_session.commit()

    first = peer_service.get_peer_comparison(db_session, "SAMPLE", first_id)
    second = peer_service.get_peer_comparison(db_session, "SAMPLE", second_id)

    assert first.chosen_by == "user"
    assert [peer.ticker for peer in first.peers] == ["PEERA"]
    assert second.chosen_by == "auto"
    assert len(second.peers) == 3


# 9. An automatic list is longer than what is shown: a peer without data is replaced by the next one
def test_failed_peer_is_replaced(db_session, fake_market, fake_peers):
    organization_id = make_organization(db_session, "Sample Org (test data)")
    fake_peers["peers"] = [
        PeerMatch("NOPE", "Gone (test data)", Decimal("1000")),
        PeerMatch("PEERA", "Peer A (test data)", Decimal("900")),
        PeerMatch("PEERB", "Peer B (test data)", Decimal("1100")),
        PeerMatch("PEERC", "Peer C (test data)", Decimal("1300")),
        PeerMatch("PEERD", "Peer D (test data)", Decimal("1400")),
        PeerMatch("PEERE", "Peer E (test data)", Decimal("1500")),
        PeerMatch("PEERF", "Peer F (test data)", Decimal("1600")),
    ]

    result = peer_service.get_peer_comparison(db_session, "SAMPLE", organization_id)

    tickers = [peer.ticker for peer in result.peers]
    assert tickers == ["PEERA", "PEERB", "PEERC", "PEERD", "PEERE"]
    assert result.skipped == ["NOPE"]
    assert result.company.source == "Test data"
    assert result.company.price_time is not None
