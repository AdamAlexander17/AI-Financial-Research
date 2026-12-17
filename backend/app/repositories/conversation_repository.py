# "Persistent" storage for conversations and messages
# This module contains repository functions for managing conversations and messages in the database.
# Ye module conversations aur messages ko database mein manage karne ke liye repository functions provide karta hai.
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.message import Message


# Making a new conversation for a specific organization and user with a given title
# basicallay ye function ek nayi conversation create karta hai aur usko return karta hai
def create_conversation(
    db: Session, organization_id: int, user_id: int, title: str
) -> Conversation:
    conversation = Conversation(
        organization_id=organization_id, user_id=user_id, title=title
    )
    db.add(conversation)
    db.flush()
    return conversation


# Getting a conversation for a specific organization and user by its ID
# because this ensures that the conversation belongs to the specified organization and user
# it is usefull for ensuring data integrity and security of the conversations
def get_conversation(
    db: Session, conversation_id: int, organization_id: int, user_id: int
) -> Conversation | None:
    return db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.organization_id == organization_id,
            Conversation.user_id == user_id,
        )
    )


# Adding a message to a specific conversation according to its ID
def add_message(db: Session, conversation_id: int, role: str, content: str) -> Message:
    message = Message(conversation_id=conversation_id, role=role, content=content)
    db.add(message)
    db.flush()
    return message


# 5. Adding a limit to fetch recent messages for a conversation
# This function retrieves the most recent messages for a given conversation, up to the specified limit, and returns them in chronological order.
def get_recent_messages(db: Session, conversation_id: int, limit: int) -> list[Message]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    ).all()
    return list(reversed(rows))