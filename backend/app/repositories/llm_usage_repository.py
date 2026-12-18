# 1. Imports
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.llm_usage import LLMUsage


# 2. Save the record of one LLM call
def create_usage(
                    db: Session,
                    organization_id: int,
                    user_id: int,
                    model: str,
                    purpose: str,
                    input_tokens: int,
                    output_tokens: int,
                    cost_usd: Decimal,
                ) -> LLMUsage:
    usage = LLMUsage(
        organization_id=organization_id,
        user_id=user_id,
        model=model,
        purpose=purpose,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
    )
    db.add(usage)
    db.flush()
    return usage


# 3. Total cost of the whole app so far
def get_total_cost(db: Session) -> Decimal:
    total = db.scalar(select(func.sum(LLMUsage.cost_usd)))
    return total or Decimal("0")


# 4. Total cost of one organization
def get_organization_cost(db: Session, organization_id: int) -> Decimal:
    total = db.scalar(
        select(func.sum(LLMUsage.cost_usd)).where(
            LLMUsage.organization_id == organization_id
        )
    )
    return total or Decimal("0")