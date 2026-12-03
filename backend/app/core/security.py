import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

import jwt
from pwdlib import PasswordHash
from starlette.concurrency import run_in_threadpool

from app.core.config import settings


_password_hasher = PasswordHash.recommended()
_JWT_ALGORITHM = "HS256"
_JWT_ISSUER = "jobpilot-ai"


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_password_hasher.hash, password)


async def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        return await run_in_threadpool(_password_hasher.verify, password, encoded_hash)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: uuid.UUID) -> tuple[str, int]:
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "jti": str(uuid.uuid4()),
        "iss": _JWT_ISSUER,
        "type": "access",
    }
    token = jwt.encode(claims, settings.SECRET_KEY.get_secret_value(), algorithm=_JWT_ALGORITHM)
    return token, expires_in


def decode_access_token(token: str) -> uuid.UUID:
    claims = jwt.decode(
        token,
        settings.SECRET_KEY.get_secret_value(),
        algorithms=[_JWT_ALGORITHM],
        issuer=_JWT_ISSUER,
        options={"require": ["sub", "exp", "iat", "jti", "type"]},
    )
    if claims.get("type") != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    try:
        return uuid.UUID(claims["sub"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise jwt.InvalidTokenError("Invalid subject") from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
