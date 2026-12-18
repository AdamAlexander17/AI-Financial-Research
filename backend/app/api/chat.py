# This module defines the chat API endpoints for sending messages and receiving responses from the LLM. 
# It handles conversation management, message history, and error handling for various scenarios.
# Provides endpoints for chat-related operations.

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.llm_client import LLMError
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.services import chat_service
from app.services.usage_service import BudgetExceededError

# 2. Router
router = APIRouter(prefix="/chat", tags=["chat"])


# 3. Chat: send a message, get an answer (login required)
@router.post("", response_model=ChatResponse)
def chat(
            data: ChatRequest,
            db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user),
        ):
    try:
        return chat_service.send_message(db, current_user, data)
    except chat_service.ConversationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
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