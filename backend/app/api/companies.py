# 1. Imports
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.models.user import User
from app.schemas.company import CompanySummary
from app.services import company_service

# 2. Router
router = APIRouter(prefix="/companies", tags=["companies"])


# 3. Summary of one company: profile, valuation and yearly ratios (login required)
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