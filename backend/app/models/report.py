# 1. Imports
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# 2. The states a report goes through
STATUS_PENDING = "pending"   # asked for, not started yet
STATUS_RUNNING = "running"   # being built right now
STATUS_DONE = "done"         # finished, the content is saved
STATUS_FAILED = "failed"     # stopped by an error, see "error"
STATUS_DELETED = "deleted"   # deleted by a user: the row stays, without its content


# 3. Report table: one research report of one company, asked for by one user.
#    It belongs to one organization. No other organization may ever see it.
class SavedReport(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # 3a. the ticker, so a list of reports can be shown without asking the market data
    ticker: Mapped[str] = mapped_column(String(30))

    # 3b. where the report stands. A report takes about a minute, so it is built
    #     after the request has been answered; the status says how far it is.
    status: Mapped[str] = mapped_column(String(20), default=STATUS_PENDING)
    #     a short reason written by our own code when the report failed
    error: Mapped[str | None] = mapped_column(String(300))

    # 3c. the finished report: sections, tables, footnotes, notes, disclosures.
    #     Empty until the status is "done".
    content: Mapped[dict | None] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
