"""Password hashing and login tokens."""

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from specdesk.config import get_settings

TOKEN_LIFETIME = timedelta(hours=1)
ALGORITHM = "HS256"

_hasher = PasswordHasher()
# Checked when the email is unknown, so both failures take the same time and
# response time does not reveal which emails have an account.
_DUMMY_HASH = _hasher.hash("not a real password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except VerifyMismatchError:
        return False
    return password_hash is not None


def require_jwt_secret() -> str:
    """Anyone can forge tokens signed with an empty or guessable key."""
    secret = get_settings().jwt_secret
    if len(secret.encode()) < 32:
        raise RuntimeError("Set SPECDESK_JWT_SECRET to at least 32 random bytes")
    return secret


def create_token(user_id: int) -> str:
    claims = {"sub": str(user_id), "exp": datetime.now(UTC) + TOKEN_LIFETIME}
    return jwt.encode(claims, require_jwt_secret(), algorithm=ALGORITHM)


def read_token(token: str) -> int | None:
    """Return the user id, or None if the token is forged, expired or malformed."""
    try:
        # The algorithm is pinned: trusting the token's own header would let a caller choose it.
        claims = jwt.decode(
            token,
            require_jwt_secret(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        return int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
