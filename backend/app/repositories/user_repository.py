from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User

# Get a user by email from the database
def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


# Get a user by ID from the database
def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


# Create a new user in the database
def create_user(  db: Session,
                  organization_id: int,
                  email: str,
                  hashed_password: str,
                  full_name: str,
                  role: str,) -> User:
    user = User(
        organization_id=organization_id,
        email=email,
        hashed_password=hashed_password,
        full_name=full_name,
        role=role,
        )
    db.add(user)
    db.flush()
    return user