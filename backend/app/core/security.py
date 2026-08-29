from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict, cast
from uuid import UUID

import jwt
from fastapi import HTTPException, status
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()


class TokenClaims(TypedDict):
    sub: str
    membership_id: str
    type: str
    iss: str
    aud: str
    iat: int
    exp: int


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def _create_token(user_id: UUID, membership_id: UUID, token_type: str, lifetime: timedelta) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "membership_id": str(membership_id),
        "type": token_type,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: UUID, membership_id: UUID) -> str:
    return _create_token(
        user_id,
        membership_id,
        "access",
        timedelta(minutes=settings.access_token_minutes),
    )


def create_refresh_token(user_id: UUID, membership_id: UUID) -> str:
    return _create_token(
        user_id,
        membership_id,
        "refresh",
        timedelta(days=settings.refresh_token_days),
    )


def _decode_token(token: str, expected_type: str) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "membership_id", "type", "iss", "aud", "iat", "exp"]},
        )
        if payload.get("type") != expected_type:
            raise ValueError("invalid token type")
        UUID(payload["sub"])
        UUID(payload["membership_id"])
        return cast(TokenClaims, payload)
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc


def decode_token(token: str) -> TokenClaims:
    return _decode_token(token, "access")


def decode_refresh_token(token: str) -> TokenClaims:
    return _decode_token(token, "refresh")
