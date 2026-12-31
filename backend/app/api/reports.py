# Routes for research reports: ask for one, look at one, list them, delete one.

# 1. Imports
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.models.user import User
from app.schemas.report import ReportInfo, ReportListItem
from app.services import report_service
from app.services.report_service import ReportBusyError, ReportLimitError, ReportPermissionError
from app.services.usage_service import BudgetExceededError

# 2. Router. No prefix: one route starts with /companies, the others with /reports.
router = APIRouter(tags=["reports"])


# 3. Ask for a report of one company (login required).
#    The answer comes at once; the report is built afterwards, in the background.
#    202 = "accepted, we are working on it".
#    200 = "a report of this company is already being built, here it is".
@router.post(
    "/companies/{ticker}/reports",
    response_model=ReportInfo,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_report(
    ticker: str,
    background_tasks: BackgroundTasks,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        report, is_new = report_service.start_report(db, current_user, ticker)
    except CompanyNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )
    except ReportLimitError as error:
        # the organization has asked for all its reports of today
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(error))
    except BudgetExceededError:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="LLM budget limit reached",
        )

    # a new report: build it after this answer has been sent
    if is_new:
        background_tasks.add_task(report_service.run_report, report.id)
    else:
        response.status_code = status.HTTP_200_OK
    return report


# 4. All reports of my organization, newest first (login required)
@router.get("/reports", response_model=list[ReportListItem])
def list_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return report_service.list_reports(db, current_user)


# 5. One report: used to ask "is my report ready yet?" and to read it (login required)
@router.get("/reports/{report_id}", response_model=ReportInfo)
def get_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = report_service.get_report(db, current_user, report_id)

    # a report of another organization is also "not found":
    # we do not even tell that it exists
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return report


# 6. Delete one report (login required). 204 = "done, nothing to send back".
@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = report_service.delete_report(db, current_user, report_id)
    except ReportPermissionError as error:
        # the report exists in my organization, but it is not mine to delete
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))
    except ReportBusyError as error:
        # the report is still being built
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))

    # a report of another organization is also "not found"
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
