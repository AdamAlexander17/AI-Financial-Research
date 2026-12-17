# 1. Imports
from pydantic import BaseModel, Field


# 2. Chat request: conversation_id na ho to nayi conversation banegi
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None


# 3. Chat response
class ChatResponse(BaseModel):
    conversation_id: int
    answer: str