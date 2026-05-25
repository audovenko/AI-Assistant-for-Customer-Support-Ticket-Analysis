from __future__ import annotations

from datetime import timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.config import AuthConfig
from app.utils import utcnow

pwd_context = CryptContext(schemes=["bcrypt_sha256"], deprecated="auto")
auth_cfg = AuthConfig()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_access_token(subject: str) -> str:
    expire = utcnow() + timedelta(minutes=auth_cfg.jwt_expire_minutes)
    payload: dict[str, Any] = {"sub": subject, "exp": expire}
    return jwt.encode(payload, auth_cfg.jwt_secret, algorithm=auth_cfg.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, auth_cfg.jwt_secret, algorithms=[auth_cfg.jwt_algorithm])
