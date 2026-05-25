from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.db import get_session
from app.models import Operator
from app.security import decode_access_token, verify_password, create_access_token
from app.utils import utcnow

bearer_scheme = HTTPBearer(auto_error=True)

def authenticate_operator(email: str, password: str) -> Operator:
    session = get_session()
    try:
        op = session.execute(select(Operator).where(Operator.email == email, Operator.is_active == True)).scalars().first()
        if not op:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        if op.locked_until and op.locked_until > utcnow():
            raise HTTPException(status_code=status.HTTP_423_LOCKED, detail="Operator is temporarily locked")
        if not verify_password(password, op.password_hash):
            op.failed_login_attempts = (op.failed_login_attempts or 0) + 1
            session.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        op.failed_login_attempts = 0
        op.last_login_at = utcnow()
        session.commit()
        return op
    finally:
        session.close()

def make_token_for_operator(op: Operator) -> str:
    return create_access_token(str(op.id))

def get_current_operator(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> Operator:
    token = credentials.credentials
    try:
        payload = decode_access_token(token)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    op_id = payload.get("sub")
    if not op_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")
    try:
        op_uuid = uuid.UUID(str(op_id))
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")
    session = get_session()
    try:
        op = session.get(Operator, op_uuid)
        if not op or not op.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Operator not found")
        return op
    finally:
        session.close()
