from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

OPERATOR_EMAIL = os.getenv("TEST_OPERATOR_EMAIL", "admin@example.com")
OPERATOR_PASSWORD = os.getenv("TEST_OPERATOR_PASSWORD", "admin123")


def _assert_response(response, expected: int = 200) -> dict[str, Any]:
    assert response.status_code == expected, response.text
    return response.json()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.api import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def operator_headers(client) -> dict[str, str]:
    response = client.post(
        "/auth/login",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )
    payload = _assert_response(response)
    token = payload.get("access_token")
    assert token, "Login response does not contain access_token"
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def departments(client, operator_headers) -> list[dict[str, Any]]:
    response = client.get("/departments", headers=operator_headers)
    payload = _assert_response(response)
    items = payload.get("items") or []
    assert items, "No departments found. Run scripts/seed_reference.py before DB tests."
    return items


@pytest.fixture
def db_session():
    from app.db import get_session

    session = get_session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def unique_sender_ref() -> str:
    import uuid

    return f"pytest-{uuid.uuid4().hex}"
