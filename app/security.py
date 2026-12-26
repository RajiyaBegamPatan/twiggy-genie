"""Password hashing and access tokens."""

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.models import AuthToken, User


def _scrypt(password: str, salt: bytes) -> bytes:
    # scrypt is slow on purpose, which makes guessing stolen passwords expensive.
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, hash_hex = stored.split("$")
    actual = _scrypt(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(actual, bytes.fromhex(hash_hex))


# Used when an email doesn't exist, so login takes the same time either way.
DUMMY_HASH = hash_password(secrets.token_hex(8))


def hash_token(token: str) -> str:
    # A plain fast hash is fine here: tokens are long and random, so they can't be guessed.
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(session: Session, user: User, label: str) -> str:
    token = "twg_" + secrets.token_urlsafe(32)
    expires_at = utcnow() + timedelta(days=get_settings().token_days)
    session.add(AuthToken(user_id=user.id, token_hash=hash_token(token), label=label, expires_at=expires_at))
    session.flush()
    return token


def user_for_token(session: Session, token: str) -> User | None:
    return session.scalar(
        select(User)
        .join(AuthToken, AuthToken.user_id == User.id)
        .where(AuthToken.token_hash == hash_token(token), AuthToken.expires_at > utcnow())
    )


def bearer_token(authorization: str | None) -> str | None:
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None
