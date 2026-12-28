# This file handles the service layer for interacting with the LLM (Large Language Model),
#  including checking budget, calling the LLM, and recording usage.
#  It provides the ask_llm function which orchestrates the LLM interaction process.
#  It also handles logging for LLM interactions.
#  It relies on the usage_service to manage budget and usage recording. which is crucial for controlling costs.


import logging

from sqlalchemy.orm import Session

from app.integrations import llm_client
from app.models.user import User
from app.services import usage_service
from app.integrations.llm_client import LLMResult

logger = logging.getLogger("app.llm")


# ask_llm function handles the process of interacting with the LLM, including budget check, LLM call, and usage recording.
# This functions is basically responsible for orchestrating the entire LLM interaction process, from budget check to usage recording.
# It takes the database session, user, messages, and purpose as input and returns the generated text.
# 2. The single entry point to the LLM for the whole app
def call_llm(
    db: Session,
    user: User,
    messages: list,
    purpose: str,
    tools: list | None = None,
    max_output_tokens: int | None = None,
) -> LLMResult:
    # 2a. Check the budget first
    usage_service.check_budget(db)

    # 2b. Call the LLM (max_output_tokens is None for the normal limit)
    result = llm_client.generate(messages, tools, max_output_tokens)

    # 2c. Record the usage
    usage = usage_service.record_usage(
        db,
        user=user,
        model=result.model,
        purpose=purpose,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )

    logger.info(
        "llm call",
        extra={
            "data": {
                "purpose": purpose,
                "model": result.model,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "cost_usd": usage.cost_usd,
            }
        },
    )
    return result


# 3. Simple version: text only, no tools
#    max_output_tokens is None for the normal limit
def ask_llm(
    db: Session,
    user: User,
    messages: list,
    purpose: str,
    max_output_tokens: int | None = None,
) -> str:
    result = call_llm(db, user, messages, purpose, max_output_tokens=max_output_tokens)
    return result.text