from __future__ import annotations

import pytest


@pytest.mark.integration
@pytest.mark.db
def test_moderation_dashboard_contract(client, operator_headers):
    response = client.get("/stats/moderation", headers=operator_headers, params={"days": 0})
    assert response.status_code == 200, response.text
    payload = response.json()

    required_keys = {
        "generated_at",
        "window_days",
        "total_tickets",
        "triage_coverage",
        "triage_state_counts",
        "manual_feedback_total",
        "feedback_accuracy",
        "email_deliveries_by_status",
        "departments",
    }
    assert required_keys <= set(payload)
    assert payload["window_days"] == 0
    assert isinstance(payload["departments"], list)
    if payload["departments"]:
        department = payload["departments"][0]
        assert {"dept_id", "predicted_count", "final_count", "feedback_total"} <= set(department)


@pytest.mark.integration
@pytest.mark.db
def test_agent_card_reports_pending_async_triage_state(client, operator_headers, unique_sender_ref):
    ingest = client.post(
        "/ingest/message",
        json={
            "channel": "api_test",
            "integration_id": "pytest-contracts",
            "sender_ref": unique_sender_ref,
            "content": "I cannot sign in because the password reset email never arrives.",
            "force_new_ticket": True,
        },
    )
    assert ingest.status_code == 200, ingest.text
    ticket_id = ingest.json()["ticket_id"]
    job_id = ingest.json()["triage_job_id"]

    card = client.get(f"/tickets/{ticket_id}/agent-card", headers=operator_headers)
    assert card.status_code == 200, card.text
    payload = card.json()
    assert payload["triage_state"] == "pending"
    assert payload["latest_triage_job_id"] == job_id
    assert payload["latest_triage_job_status"] == "pending"
    assert payload["agent_card"] == {}
