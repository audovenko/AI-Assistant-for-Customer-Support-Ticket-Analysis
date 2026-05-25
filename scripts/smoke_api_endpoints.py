from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from app.api import app


OPERATOR_EMAIL = os.getenv("TEST_OPERATOR_EMAIL", "admin@example.com")
OPERATOR_PASSWORD = os.getenv("TEST_OPERATOR_PASSWORD", "admin123")


def fail(message: str) -> None:
    raise AssertionError(message)


def assert_status(name: str, response, expected: int = 200) -> dict[str, Any]:
    print(f"{name}: {response.status_code}")
    if response.status_code != expected:
        print(response.text)
        fail(f"{name} expected {expected}, got {response.status_code}")
    try:
        return response.json()
    except ValueError:
        fail(f"{name} returned non-JSON response")


def assert_status_in(name: str, response, expected: set[int]) -> dict[str, Any]:
    print(f"{name}: {response.status_code}")
    if response.status_code not in expected:
        print(response.text)
        fail(f"{name} expected one of {sorted(expected)}, got {response.status_code}")
    try:
        return response.json()
    except ValueError:
        fail(f"{name} returned non-JSON response")


def assert_error_detail(payload: dict[str, Any], name: str) -> None:
    if "detail" not in payload:
        fail(f"{name} response does not contain detail")


def assert_key(payload: dict[str, Any], key: str, name: str) -> Any:
    value = payload.get(key)
    if value in (None, ""):
        fail(f"{name} response does not contain non-empty {key}")
    return value


def main() -> int:
    sender_ref = f"smoke-postman-{int(time.time())}"
    missing_ticket_id = "00000000-0000-0000-0000-000000000000"

    with TestClient(app) as client:
        invalid_login = assert_status(
            "NEG POST /auth/login invalid password",
            client.post(
                "/auth/login",
                json={"email": OPERATOR_EMAIL, "password": "definitely-wrong-password"},
            ),
            expected=401,
        )
        assert_error_detail(invalid_login, "invalid login")

        missing_auth = assert_status_in(
            "NEG GET /tickets without auth",
            client.get("/tickets"),
            expected={401, 403},
        )
        assert_error_detail(missing_auth, "missing auth")

        invalid_token = assert_status(
            "NEG GET /tickets invalid token",
            client.get("/tickets", headers={"Authorization": "Bearer not-a-valid-token"}),
            expected=401,
        )
        assert_error_detail(invalid_token, "invalid token")

        bad_limit = assert_status(
            "NEG GET /tickets invalid limit",
            client.get("/tickets", headers={"Authorization": "Bearer not-a-valid-token"}, params={"limit": 0}),
            expected=401,
        )
        assert_error_detail(bad_limit, "invalid token before query validation")

        login = assert_status(
            "POST /auth/login",
            client.post(
                "/auth/login",
                json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
            ),
        )
        token = assert_key(login, "access_token", "login")
        headers = {"Authorization": f"Bearer {token}"}

        me = assert_status("GET /auth/me", client.get("/auth/me", headers=headers))
        if me.get("email") != OPERATOR_EMAIL:
            fail(f"GET /auth/me returned unexpected email: {me.get('email')}")

        bad_limit_authenticated = assert_status(
            "NEG GET /tickets invalid limit authenticated",
            client.get("/tickets", headers=headers, params={"limit": 0}),
            expected=422,
        )
        assert_error_detail(bad_limit_authenticated, "invalid limit")

        departments = assert_status("GET /departments", client.get("/departments", headers=headers))
        dept_items = departments.get("items") or []
        if not dept_items:
            fail("GET /departments returned empty items")
        dept_id = dept_items[0]["dept_id"]
        print(f"Using dept_id: {dept_id}")

        ingest = assert_status(
            "POST /ingest/message",
            client.post(
                "/ingest/message",
                json={
                    "channel": "api_test",
                    "integration_id": "smoke",
                    "sender_ref": sender_ref,
                    "content": "Smoke test request: payment does not pass after card confirmation.",
                    "force_new_ticket": True,
                },
            ),
        )
        ticket_id = assert_key(ingest, "ticket_id", "ingest")
        assert_key(ingest, "message_id", "ingest")
        assert_key(ingest, "triage_job_id", "ingest")

        tickets = assert_status("GET /tickets", client.get("/tickets", headers=headers, params={"limit": 20}))
        if not isinstance(tickets.get("items"), list):
            fail("GET /tickets did not return items list")

        messages = assert_status(
            "GET /tickets/{ticket_id}/messages",
            client.get(f"/tickets/{ticket_id}/messages", headers=headers),
        )
        if not messages.get("items"):
            fail("Ticket messages are empty after ingest")

        agent_card = assert_status(
            "GET /tickets/{ticket_id}/agent-card",
            client.get(f"/tickets/{ticket_id}/agent-card", headers=headers),
        )
        if agent_card.get("ticket_id") != ticket_id:
            fail("Agent card ticket_id mismatch")

        assign = assert_status(
            "PATCH /tickets/{ticket_id}/assign",
            client.patch(
                f"/tickets/{ticket_id}/assign",
                headers=headers,
                json={
                    "dept_id": dept_id,
                    "reason": "Smoke test manual routing",
                    "quality_score": 5,
                },
            ),
        )
        if assign.get("assigned_dept_id") != dept_id:
            fail("Assign response assigned_dept_id mismatch")

        operator_message = assert_status(
            "POST /tickets/{ticket_id}/messages",
            client.post(
                f"/tickets/{ticket_id}/messages",
                headers=headers,
                json={
                    "author_type": "operator",
                    "content": "Smoke test operator reply.",
                    "metadata": {"source": "smoke_api_endpoints"},
                },
            ),
        )
        assert_key(operator_message, "triage_job_id", "operator message")

        status_update = assert_status(
            "PATCH /tickets/{ticket_id}/status",
            client.patch(
                f"/tickets/{ticket_id}/status",
                headers=headers,
                json={"status": "waiting_customer", "comment": "Smoke test status update"},
            ),
        )
        if status_update.get("status") != "waiting_customer":
            fail("Status update response mismatch")

        escalation = assert_status(
            "POST /tickets/{ticket_id}/escalate",
            client.post(
                f"/tickets/{ticket_id}/escalate",
                headers=headers,
                json={
                    "dept_id": dept_id,
                    "include_history": True,
                    "body_prefix": "Smoke test escalation.",
                    "mark_waiting_department": False,
                },
            ),
        )
        if escalation.get("delivery_status") not in {"sent", "failed", "skipped"}:
            fail(f"Unexpected delivery_status: {escalation.get('delivery_status')}")
        assert_key(escalation, "delivery_id", "escalation")

        deliveries = assert_status(
            "GET /tickets/{ticket_id}/email-deliveries",
            client.get(f"/tickets/{ticket_id}/email-deliveries", headers=headers),
        )
        if not isinstance(deliveries.get("items"), list):
            fail("Email deliveries did not return items list")

        invalid_uuid_messages = assert_status(
            "NEG GET /tickets/{ticket_id}/messages invalid uuid",
            client.get("/tickets/not-a-uuid/messages", headers=headers),
            expected=400,
        )
        assert_error_detail(invalid_uuid_messages, "invalid uuid messages")

        missing_messages = assert_status(
            "NEG GET /tickets/{ticket_id}/messages missing ticket",
            client.get(f"/tickets/{missing_ticket_id}/messages", headers=headers),
            expected=404,
        )
        assert_error_detail(missing_messages, "missing ticket messages")

        missing_agent_card = assert_status(
            "NEG GET /tickets/{ticket_id}/agent-card missing ticket",
            client.get(f"/tickets/{missing_ticket_id}/agent-card", headers=headers),
            expected=404,
        )
        assert_error_detail(missing_agent_card, "missing agent card")

        invalid_author = assert_status(
            "NEG POST /tickets/{ticket_id}/messages invalid author_type",
            client.post(
                f"/tickets/{ticket_id}/messages",
                headers=headers,
                json={"author_type": "customer", "content": "Should fail"},
            ),
            expected=400,
        )
        assert_error_detail(invalid_author, "invalid author")

        empty_message = assert_status(
            "NEG POST /tickets/{ticket_id}/messages empty content",
            client.post(
                f"/tickets/{ticket_id}/messages",
                headers=headers,
                json={"author_type": "operator", "content": ""},
            ),
            expected=422,
        )
        assert_error_detail(empty_message, "empty message")

        bad_status = assert_status(
            "NEG PATCH /tickets/{ticket_id}/status unsupported status",
            client.patch(
                f"/tickets/{ticket_id}/status",
                headers=headers,
                json={"status": "not_a_status"},
            ),
            expected=400,
        )
        assert_error_detail(bad_status, "unsupported status")

        missing_status = assert_status(
            "NEG PATCH /tickets/{ticket_id}/status missing ticket",
            client.patch(
                f"/tickets/{missing_ticket_id}/status",
                headers=headers,
                json={"status": "closed"},
            ),
            expected=404,
        )
        assert_error_detail(missing_status, "missing status ticket")

        missing_assign = assert_status(
            "NEG PATCH /tickets/{ticket_id}/assign missing ticket",
            client.patch(
                f"/tickets/{missing_ticket_id}/assign",
                headers=headers,
                json={"dept_id": dept_id, "reason": "Should fail"},
            ),
            expected=404,
        )
        assert_error_detail(missing_assign, "missing assign ticket")

        bad_quality_score = assert_status(
            "NEG PATCH /tickets/{ticket_id}/assign invalid quality_score",
            client.patch(
                f"/tickets/{ticket_id}/assign",
                headers=headers,
                json={"dept_id": dept_id, "quality_score": 6},
            ),
            expected=422,
        )
        assert_error_detail(bad_quality_score, "invalid quality score")

        missing_escalation = assert_status(
            "NEG POST /tickets/{ticket_id}/escalate missing ticket",
            client.post(
                f"/tickets/{missing_ticket_id}/escalate",
                headers=headers,
                json={"dept_id": dept_id},
            ),
            expected=404,
        )
        assert_error_detail(missing_escalation, "missing escalation ticket")

        skipped_escalation = assert_status(
            "NEG POST /tickets/{ticket_id}/escalate without dept_id is skipped",
            client.post(
                f"/tickets/{ticket_id}/escalate",
                headers=headers,
                json={"include_history": False, "mark_waiting_department": False},
            ),
        )
        if skipped_escalation.get("delivery_status") != "skipped":
            fail("Escalation without dept_id should return delivery_status=skipped")
        assert_key(skipped_escalation, "delivery_id", "skipped escalation")

    print("Smoke endpoint tests passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Smoke endpoint tests failed: {exc}", file=sys.stderr)
        raise
