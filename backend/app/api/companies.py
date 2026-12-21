# 1. Imports
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.models.user import User
from app.schemas.company import (
    CompanyMatchInfo,
    CompanySummary,
    EstimateReportInfo,
    PeerComparisonInfo,
    PeerListUpdate,
)
from app.services import company_service, peer_service, valuation_service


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
        return company_service.get_company_summary(db, ticker)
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