from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.db import get_session
from app.models import TriageRun
from tests.helpers import (
    choose_two_departments,
    complete_triage_job_for_test,
    mark_triage_job_processing_for_test,
    persist_structured_triage_result,
)
from tests.fakes import make_fake_triage_service_with_llm_error


@pytest.mark.e2e
@pytest.mark.db
def test_functional_ticket_triage_and_manual_routing_flow(
    client,
    operator_headers,
    departments,
    unique_sender_ref,
):
    predicted_dept_id, final_dept_id = choose_two_departments(departments)
    alternative_depts = [item["dept_id"] for item in departments if item["dept_id"] != predicted_dept_id]

    ingest = client.post(
        "/ingest/message",
        json={
            "channel": "api_test",
            "integration_id": "pytest-e2e",
            "sender_ref": unique_sender_ref,
            "content": "Payment fails with a 3DS card confirmation error. I also need an invoice.",
            "force_new_ticket": True,
        },
    )
    assert ingest.status_code == 200, ingest.text
    created = ingest.json()
    ticket_id = created["ticket_id"]
    first_job_id = created["triage_job_id"]
    assert created["triage_status"] == "pending"

    job = client.get(f"/triage-jobs/{first_job_id}", headers=operator_headers)
    assert job.status_code == 200, job.text
    assert job.json()["status"] == "pending"

    first_triage_run_id = persist_structured_triage_result(
        ticket_id=ticket_id,
        message_id=created["message_id"],
        predicted_dept_id=predicted_dept_id,
        alternative_dept_ids=alternative_depts,
        job_id=first_job_id,
        confidence=0.79,
    )
    first_card = client.get(f"/tickets/{ticket_id}/agent-card", headers=operator_headers)
    assert first_card.status_code == 200, first_card.text
    assert first_card.json()["triage_state"] == "ready"
    assert first_card.json()["triage_run_id"] == first_triage_run_id

    customer_message = client.post(
        f"/tickets/{ticket_id}/customer-message",
        json={
            "channel": "api_test",
            "integration_id": "pytest-e2e",
            "sender_ref": unique_sender_ref,
            "content": "The bank app says code 41 after confirmation. The payment is still not completed.",
        },
    )
    assert customer_message.status_code == 200, customer_message.text
    updated = customer_message.json()
    latest_message_id = updated["message_id"]
    latest_job_id = updated["triage_job_id"]

    pending_card = client.get(f"/tickets/{ticket_id}/agent-card", headers=operator_headers)
    assert pending_card.status_code == 200, pending_card.text
    assert pending_card.json()["triage_state"] == "stale_pending"

    mark_triage_job_processing_for_test(latest_job_id)
    processing_job = client.get(f"/triage-jobs/{latest_job_id}", headers=operator_headers)
    assert processing_job.status_code == 200, processing_job.text
    assert processing_job.json()["status"] == "processing"

    processing_card = client.get(f"/tickets/{ticket_id}/agent-card", headers=operator_headers)
    assert processing_card.status_code == 200, processing_card.text
    assert processing_card.json()["triage_state"] == "stale_processing"

    triage_run_id = persist_structured_triage_result(
        ticket_id=ticket_id,
        message_id=latest_message_id,
        predicted_dept_id=predicted_dept_id,
        alternative_dept_ids=alternative_depts,
        job_id=latest_job_id,
        confidence=0.87,
    )

    completed_job = client.get(f"/triage-jobs/{latest_job_id}", headers=operator_headers)
    assert completed_job.status_code == 200, completed_job.text
    assert completed_job.json()["status"] == "completed"

    agent_card = client.get(f"/tickets/{ticket_id}/agent-card", headers=operator_headers)
    assert agent_card.status_code == 200, agent_card.text
    card_payload = agent_card.json()
    assert card_payload["triage_state"] == "ready"
    assert card_payload["triage_run_id"] == triage_run_id
    card = card_payload["agent_card"]
    assert card["summary"]
    assert card["routing"]["top3"][0]["dept_id"] == predicted_dept_id
    assert card["routing"]["confidence"] == pytest.approx(0.87)
    assert card["questions"]
    assert card["draft_reply"]
    assert {ref["kb_id"] for ref in card["kb_refs"]} >= {"kb_005", "kb_006"}

    operator_message = client.post(
        f"/tickets/{ticket_id}/messages",
        headers=operator_headers,
        json={
            "author_type": "operator",
            "content": "Please send the last four card digits and the exact payment time.",
            "metadata": {"source": "pytest-e2e"},
        },
    )
    assert operator_message.status_code == 200, operator_message.text
    assert operator_message.json()["triage_status"] == "pending"

    messages = client.get(f"/tickets/{ticket_id}/messages", headers=operator_headers)
    assert messages.status_code == 200, messages.text
    message_items = messages.json()["items"]
    assert any(item["author_type"] == "customer" for item in message_items)
    assert any(item["author_type"] == "operator" for item in message_items)

    assign = client.patch(
        f"/tickets/{ticket_id}/assign",
        headers=operator_headers,
        json={
            "dept_id": final_dept_id,
            "reason": "Pytest specialist correction after reviewing the ticket.",
            "quality_score": 3,
        },
    )
    assert assign.status_code == 200, assign.text
    assign_payload = assign.json()
    assert assign_payload["assigned_dept_id"] == final_dept_id
    assert assign_payload["triage_run_id"] == triage_run_id
    assert assign_payload["was_rerouted"] is True

    close = client.patch(
        f"/tickets/{ticket_id}/status",
        headers=operator_headers,
        json={"status": "closed", "comment": "Pytest flow completed."},
    )
    assert close.status_code == 200, close.text
    assert close.json()["status"] == "closed"

    stats = client.get("/stats/moderation", headers=operator_headers, params={"days": 0})
    assert stats.status_code == 200, stats.text
    stats_payload = stats.json()
    assert stats_payload["manual_feedback_total"] >= 1
    assert stats_payload["feedback_comparison_total"] >= 1
    assert stats_payload["rerouted_routes"] >= 1


@pytest.mark.e2e
@pytest.mark.db
def test_llm_error_is_persisted_as_fallback_agent_card(
    client,
    operator_headers,
    unique_sender_ref,
    monkeypatch,
):
    ingest = client.post(
        "/ingest/message",
        json={
            "channel": "api_test",
            "integration_id": "pytest-llm-error",
            "sender_ref": unique_sender_ref,
            "content": "Payment fails with 3DS card error.",
            "force_new_ticket": True,
        },
    )
    assert ingest.status_code == 200, ingest.text
    created = ingest.json()

    service = make_fake_triage_service_with_llm_error(monkeypatch)
    out = service.triage_and_persist(
        ticket_id=created["ticket_id"],
        message_id=created["message_id"],
        message="Payment fails with 3DS card error.",
    )
    complete_triage_job_for_test(created["triage_job_id"])

    assert out["agent_card"]["routing"]["top3"][0]["dept_id"] == "D02"
    assert out["agent_card"]["kb_refs"]

    agent_card = client.get(f"/tickets/{created['ticket_id']}/agent-card", headers=operator_headers)
    assert agent_card.status_code == 200, agent_card.text
    payload = agent_card.json()
    assert payload["triage_state"] == "ready"
    assert payload["agent_card"]["routing"]["top3"][0]["dept_id"] == "D02"

    session = get_session()
    try:
        run = session.execute(
            select(TriageRun).where(TriageRun.id == uuid.UUID(payload["triage_run_id"]))
        ).scalars().first()
        assert run is not None
        assert run.model == "retrieval-only"
        assert "synthetic llm outage" in (run.raw_llm_output or {}).get("error", "")
    finally:
        session.close()
