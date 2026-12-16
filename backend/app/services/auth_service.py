from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories import organization_repository, user_repository
from app.schemas.auth import LoginRequest, RegisterRequest

# Custom exceptions for authentication errors
class EmailAlreadyRegisteredError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass



# Register a new user along with their organization
def register_user(db: Session, data: RegisterRequest) -> User:
    email = data.email.lower()

    if user_repository.get_user_by_email(db, email) is not None:
        raise EmailAlreadyRegisteredError()

    organization = organization_repository.create_organization(
        db, data.organization_name
    )
    user = user_repository.create_user(
        db,
        organization_id=organization.id,
        email=email,
        hashed_password=hash_password(data.password),
        full_name=data.full_name,
        role="admin",
    )
    db.commit()
    db.refresh(user)
    return user



# 4. Login: Verify user credentials and return access token
def login_user(db: Session, data: LoginRequest) -> str:
    user = user_repository.get_user_by_email(db, data.email.lower())

    if user is None or not verify_password(data.password, user.hashed_password):
        raise InvalidCredentialsError()

    if not user.is_active:
        raise InvalidCredentialsError()

    return create_access_token(user.id)