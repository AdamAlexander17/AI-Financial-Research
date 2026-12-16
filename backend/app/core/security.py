from datetime import datetime, timedelta , timezone

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

password_hasher = PasswordHash.recommended()

# converting plain password to hashed password
def hash_password(password: str) -> str:
    return password_hasher.hash(password)


# verifying plain password against hashed password
def verify_password(password: str, hashed_password: str) -> bool:
    return password_hasher.verify(password, hashed_password)



# creating JWT access token for user
def create_access_token(user_id: int) -> str:
    expire_time = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    payload = {"sub": str(user_id), "exp": expire_time}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)



# decoding JWT access token to get user ID
def decode_access_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        return int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None