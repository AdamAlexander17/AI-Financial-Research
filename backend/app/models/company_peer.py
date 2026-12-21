# 1. Imports
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 2. Company peer table: one row = one peer of one company.
#    organization_id is empty for the automatic list (public market data).
#    It is set for a list that one organization chose itself.
class CompanyPeer(Base):
    __tablename__ = "company_peers"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    peer_ticker: Mapped[str] = mapped_column(String(30))
    peer_name: Mapped[str] = mapped_column(String(255))
    chosen_by: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )