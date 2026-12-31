# 1. Imports
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.llm_client import LLMError
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.integrations.vector_store_client import VectorStoreError
from app.models.user import User
from app.schemas.company import (
    AnnualReportPageInfo,
    AnnualReportReadInfo,
    AnnualReportReadRequest,
    AnnualReportValueInfo,
    CompanyMatchInfo,
    CompanySummary,
    EstimateReportInfo,
    FinancialUploadInfo,
    PeerComparisonInfo,
    PeerListUpdate,
    ShareholdingReadInfo,
    ShareholdingReadRequest,
    ShareholdingTableInfo,
)
from app.services import (
    annual_report_service,
    company_service,
    financial_upload_service,
    peer_service,
    shareholding_read_service,
    valuation_service,
)
from app.services.annual_report_service import (
    AnnualReportError,
    AnnualReportPermissionError,
)
from app.services.financial_upload_service import UploadPermissionError
from app.services.shareholding_read_service import (
    ShareholdingError,
    ShareholdingPermissionError,
)
from app.services.screener_excel_service import ScreenerExcelError
from app.services.usage_service import BudgetExceededError


# 2. Router
router = APIRouter(prefix="/companies", tags=["companies"])


# 3. Search: find the ticker of a company by its name (login required)
@router.get("/search", response_model=list[CompanyMatchInfo])
def search_companies(
    q: str = Query(min_length=2, max_length=50),
    current_user: User = Depends(get_current_user),
):
    try:
        return company_service.search_companies(q)
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )


# 4. Summary of one company: profile, valuation and yearly ratios (login required)
@router.get("/{ticker}/summary", response_model=CompanySummary)
def company_summary(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return company_service.get_company_summary(db, ticker, current_user.organization_id)
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )


# 5. Peer comparison of one company (login required)
@router.get("/{ticker}/peers", response_model=PeerComparisonInfo)
def company_peers(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return peer_service.get_peer_comparison(db, ticker, current_user.organization_id)
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )


# 6. The user's organization chooses its own peers for one company
@router.put("/{ticker}/peers", response_model=PeerComparisonInfo)
def set_company_peers(
    ticker: str,
    body: PeerListUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        peer_service.set_user_peers(db, ticker, current_user.organization_id, body.tickers)
        return peer_service.get_peer_comparison(db, ticker, current_user.organization_id)
    except peer_service.PeerListError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )


# 7. Remove the organization's own peers: back to the automatic list
@router.delete("/{ticker}/peers", status_code=status.HTTP_204_NO_CONTENT)
def clear_company_peers(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    peer_service.clear_user_peers(db, ticker, current_user.organization_id)



# 8. Estimates and valuation grid of one company (login required)
@router.get("/{ticker}/estimates", response_model=EstimateReportInfo)
def company_estimates(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return valuation_service.get_estimate_report(db, ticker, current_user.organization_id)
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )




# 9. Upload a Screener Excel export for one company (login required).
#    The numbers are saved for the user's organization only.
#    201 = "saved". The answer lists warnings when the file and the market data disagree.
@router.post(
    "/{ticker}/financials",
    response_model=FinancialUploadInfo,
    status_code=status.HTTP_201_CREATED,
)
def upload_company_financials(
    ticker: str,
    file: UploadFile,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 9a. read one byte more than the limit: enough to know the file is too large,
    #     without loading a huge file into memory
    data = file.file.read(financial_upload_service.MAX_FILE_BYTES + 1)

    # 9b. the service does the work; every error becomes a clear answer
    try:
        result = financial_upload_service.upload_screener_excel(
            db, current_user, ticker, file.filename, data
        )
    except ScreenerExcelError as error:
        # the file is the problem
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    except UploadPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )

    # 9c. build the answer from the saved upload
    return FinancialUploadInfo(
        ticker=result.ticker,
        filename=result.upload.filename,
        company_name_in_file=result.upload.company_name_in_file,
        source=result.upload.source,
        years=result.years,
        first_period_end=result.first_period_end,
        last_period_end=result.last_period_end,
        uploaded_at=result.upload.created_at,
        warnings=result.warnings,
    )


# 10. Delete the organization's uploaded numbers for one company (login required).
#     204 = "done". The company goes back to market data only.
@router.delete("/{ticker}/financials", status_code=status.HTTP_204_NO_CONTENT)
def delete_company_financials(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = financial_upload_service.delete_upload(db, current_user, ticker)
    except UploadPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No uploaded financials for this company",
        )


# 11. Read numbers from an uploaded annual report and save them (login required).
#     The numbers are saved for the user's organization only.
#     201 = "saved". The answer lists every saved number with its page,
#     and every page that was tried.
@router.post(
    "/{ticker}/annual-report-values",
    response_model=AnnualReportReadInfo,
    status_code=status.HTTP_201_CREATED,
)
def read_company_annual_report(
    ticker: str,
    data: AnnualReportReadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 11a. the service does the work; every error becomes a clear answer
    try:
        result = annual_report_service.read_annual_report(
            db, current_user, ticker, data.document_id
        )
    except AnnualReportError as error:
        # the document is the problem: not found, or not ready yet
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    except AnnualReportPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except BudgetExceededError:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="LLM budget limit reached",
        )
    except LLMError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI model is unavailable right now",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )
    except VectorStoreError:
        # the pages could not be read from the search index: nothing was saved
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The search index is not available. Nothing was saved. Please try again later.",
        )

    # 11b. build the answer: copy each saved number and each tried page
    values = []
    for value in result.values:
        values.append(
            AnnualReportValueInfo(
                item=value.item,
                period_end=value.period_end,
                value=value.value,
                page_number=value.page_number,
                quote=value.quote,
                unit=value.unit,
            )
        )

    pages = []
    for page in result.pages:
        pages.append(
            AnnualReportPageInfo(
                group=page.group,
                page_number=page.page_number,
                accepted=page.accepted,
                reason=page.reason,
            )
        )

    return AnnualReportReadInfo(
        ticker=result.ticker,
        document_id=result.document_id,
        values=values,
        pages=pages,
    )


# 12. Delete the organization's annual report numbers for one company (login required).
#     204 = "done". The uploaded PDF itself is not deleted.
@router.delete(
    "/{ticker}/annual-report-values",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_company_annual_report_values(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = annual_report_service.delete_annual_report_values(
            db, current_user, ticker
        )
    except AnnualReportPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No annual report values for this company",
        )


# 13. Read the shareholding pattern from an uploaded annual report and save it
#     (login required). The table is saved for the user's organization only.
#     Code alone reads it: no AI model is asked, so this costs nothing.
#     201 = "done". The answer lists every saved table with its page, and every
#     table that was found and refused, with the reason.
@router.post(
    "/{ticker}/shareholding",
    response_model=ShareholdingReadInfo,
    status_code=status.HTTP_201_CREATED,
)
def read_company_shareholding(
    ticker: str,
    data: ShareholdingReadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 13a. the service does the work; every error becomes a clear answer
    try:
        result = shareholding_read_service.read_shareholding(
            db, current_user, ticker, data.document_id
        )
    except ShareholdingError as error:
        # the document is the problem: not found, not ready, or of another company
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    except ShareholdingPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except CompanyNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )
    except VectorStoreError:
        # the pages could not be read from the search index: nothing was saved
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The search index is not available. Nothing was saved. Please try again later.",
        )

    # 13b. build the answer: the saved tables and a note for every table that was found
    pages = []
    for page in result.pages:
        pages.append(
            AnnualReportPageInfo(
                group=page.group,
                page_number=page.page_number,
                accepted=page.accepted,
                reason=page.reason,
            )
        )

    return ShareholdingReadInfo(
        ticker=result.ticker,
        document_id=result.document_id,
        tables=[ShareholdingTableInfo.model_validate(table) for table in result.tables],
        pages=pages,
    )


# 14. Delete the organization's shareholding pattern for one company (login required).
#     204 = "done". The uploaded PDF itself is not deleted.
@router.delete(
    "/{ticker}/shareholding",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_company_shareholding(
    ticker: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = shareholding_read_service.delete_shareholding(db, current_user, ticker)
    except ShareholdingPermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No shareholding pattern for this company",
        )
