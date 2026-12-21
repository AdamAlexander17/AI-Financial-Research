# 1. Imports
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.integrations.market_data_client import PeerMatch
from app.models.company_peer import CompanyPeer


# 2. Get one saved peer list of a company.
#    organization_id=None gives the automatic list, a number gives that organization's own list.
def get_peers(db: Session, company_id: int, organization_id: int | None) -> list[CompanyPeer]:
    rows = db.scalars(
        select(CompanyPeer)
        .where(
            CompanyPeer.company_id == company_id,
            CompanyPeer.organization_id == organization_id,
        )
        .order_by(CompanyPeer.id)
    ).all()
    return list(rows)


# 3. Replace one peer list of a company: delete the old rows, add the new ones
def replace_peers(
    db: Session,
    company_id: int,
    organization_id: int | None,
    chosen_by: str,
    method: str,
    peers: list[PeerMatch],
) -> None:
    db.execute(
        delete(CompanyPeer).where(
            CompanyPeer.company_id == company_id,
            CompanyPeer.organization_id == organization_id,
        )
    )
    for peer in peers:
        db.add(
            CompanyPeer(
                company_id=company_id,
                organization_id=organization_id,
                peer_ticker=peer.ticker,
                peer_name=peer.name,
                chosen_by=chosen_by,
                method=method,
            )
        )
    db.flush()