# This file is the only one that talks to the "reports" table.
# Every question carries the organization: this is the isolation rule.
# Nothing here commits; the service that calls these functions does.

# 1. Imports
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.report import (
    STATUS_DELETED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    SavedReport,
)

# 2. A list of reports is never longer than this
MAX_LISTED_REPORTS = 50

#    An error text longer than the column is cut
MAX_ERROR_CHARS = 300


# 3. A new report that waits to be built
def create_report(
    db: Session, organization_id: int, company_id: int, created_by: int, ticker: str
) -> SavedReport:
    report = SavedReport(
        organization_id=organization_id,
        company_id=company_id,
        created_by=created_by,
        ticker=ticker,
        status=STATUS_PENDING,
    )
    db.add(report)
    # flush now, so the database gives the report its id
    db.flush()
    return report


# 4. One report of one organization. A report of another organization is "not there",
#    and so is a deleted one.
def get_report(db: Session, organization_id: int, report_id: int) -> SavedReport | None:
    return db.scalars(
        select(SavedReport).where(
            SavedReport.id == report_id,
            SavedReport.organization_id == organization_id,
            SavedReport.status != STATUS_DELETED,
        )
    ).first()


# 5. The reports of one organization, newest first. Deleted ones are not listed.
def list_reports(db: Session, organization_id: int) -> list[SavedReport]:
    rows = db.scalars(
        select(SavedReport)
        .where(
            SavedReport.organization_id == organization_id,
            SavedReport.status != STATUS_DELETED,
        )
        .order_by(SavedReport.created_at.desc(), SavedReport.id.desc())
        .limit(MAX_LISTED_REPORTS)
    ).all()
    return list(rows)


# 6. The report is being built now
def mark_running(db: Session, report: SavedReport) -> None:
    report.status = STATUS_RUNNING
    db.flush()


# 7. The report is finished: save it
def mark_done(db: Session, report: SavedReport, content: dict) -> None:
    report.status = STATUS_DONE
    report.content = content
    report.error = None
    report.finished_at = datetime.now(timezone.utc)
    db.flush()


# 8. The report could not be built: save the reason, and no content
def mark_failed(db: Session, report: SavedReport, error: str) -> None:
    report.status = STATUS_FAILED
    report.content = None
    report.error = error[:MAX_ERROR_CHARS]
    report.finished_at = datetime.now(timezone.utc)
    db.flush()


# 9. One report by its id alone. ONLY for the background job: it has no user,
#    and it got the id from our own code, never from a request.
def get_report_for_job(db: Session, report_id: int) -> SavedReport | None:
    return db.get(SavedReport, report_id)


# 10. The report of one company that is still waiting or being built, if there is one
def get_unfinished(db: Session, organization_id: int, company_id: int) -> SavedReport | None:
    return db.scalars(
        select(SavedReport).where(
            SavedReport.organization_id == organization_id,
            SavedReport.company_id == company_id,
            SavedReport.status.in_([STATUS_PENDING, STATUS_RUNNING]),
        )
    ).first()


# 11. Every report that is still waiting or being built, of all organizations.
#     ONLY for the check at server start.
def list_unfinished(db: Session) -> list[SavedReport]:
    rows = db.scalars(
        select(SavedReport).where(SavedReport.status.in_([STATUS_PENDING, STATUS_RUNNING]))
    ).all()
    return list(rows)


# 12. Delete a report: its content and its error text are removed, the row stays.
#     The row still counts for the daily limit (see count_since). If it were removed,
#     a user could ask for a report, delete it and ask again, without end.
def mark_deleted(db: Session, report: SavedReport) -> None:
    report.status = STATUS_DELETED
    report.content = None
    report.error = None
    db.flush()


# 13. Number of reports one organization asked for since a point in time.
#     Every report counts, whatever became of it: done, failed or deleted.
def count_since(db: Session, organization_id: int, since: datetime) -> int:
    count = db.scalar(
        select(func.count(SavedReport.id)).where(
            SavedReport.organization_id == organization_id,
            SavedReport.created_at >= since,
        )
    )
    return count or 0
