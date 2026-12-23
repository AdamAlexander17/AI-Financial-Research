# 1. Imports
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.llm_usage import LLMUsage
from app.models.user import User
from app.repositories import llm_usage_repository

ONE_MILLION = Decimal("1000000")


# 2. Error raised when the budget is used up
class BudgetExceededError(Exception):
    pass


# 3. Calculate the cost from tokens (prices are per 1 million tokens)
def calculate_cost(
    input_tokens: int,
    output_tokens: int,
    input_price_per_million: Decimal,
    output_price_per_million: Decimal,
) -> Decimal:
    input_cost = Decimal(input_tokens) * input_price_per_million / ONE_MILLION
    output_cost = Decimal(output_tokens) * output_price_per_million / ONE_MILLION
    return input_cost + output_cost


# 4. BEFORE an LLM call: is there budget left?
def check_budget(db: Session) -> None:
    total_cost = llm_usage_repository.get_total_cost(db)
    if total_cost >= settings.llm_budget_usd:
        raise BudgetExceededError()


# 5. AFTER an LLM call: record the usage
def record_usage(
                    db: Session,
                    user: User,
                    model: str,
                    purpose: str,
                    input_tokens: int,
                    output_tokens: int,
                ) -> LLMUsage:
    cost_usd = calculate_cost(
        input_tokens,
        output_tokens,
        settings.llm_input_price_per_million,
        settings.llm_output_price_per_million,
    )
    usage = llm_usage_repository.create_usage(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        model=model,
        purpose=purpose,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
    )
    db.commit()
    return usage





# 6. AFTER an embedding call: record the usage.
#    Embeddings have their own price and only input tokens (the model writes no text).
#    The background job has no logged-in user, so we take the two ids and not a User.
def record_embedding_usage(
    db: Session,
    organization_id: int,
    user_id: int,
    model: str,
    purpose: str,
    tokens: int,
) -> LLMUsage:
    # 6a. cost = tokens * price per one million tokens
    cost_usd = Decimal(tokens) * settings.embedding_price_per_million / ONE_MILLION

    # 6b. one row in the same table as the LLM calls, so the budget counts both
    usage = llm_usage_repository.create_usage(
        db,
        organization_id=organization_id,
        user_id=user_id,
        model=model,
        purpose=purpose,
        input_tokens=tokens,
        output_tokens=0,
        cost_usd=cost_usd,
    )
    db.commit()
    return usage