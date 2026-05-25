from __future__ import annotations

from typing import Any


def choose_two_departments(departments: list[dict[str, Any]]) -> tuple[str, str]:
    dept_ids = [item["dept_id"] for item in departments if item.get("dept_id")]
    assert len(dept_ids) >= 2, "At least two departments are required for reroute tests"
    return dept_ids[0], dept_ids[1]


def make_agent_card(
    *,
    predicted_dept_id: str,
    alternative_dept_ids: list[str] | None = None,
    confidence: float = 0.87,
) -> dict[str, Any]:
    alternatives = [dept_id for dept_id in (alternative_dept_ids or []) if dept_id != predicted_dept_id]
    top3 = [{"dept_id": predicted_dept_id, "score": confidence}]
    for idx, dept_id in enumerate(alternatives[:2], start=1):
        top3.append({"dept_id": dept_id, "score": max(0.01, confidence - 0.2 * idx)})

    return {
        "language": "ru",
        "routing": {
            "top3": top3,
            "confidence": confidence,
            "needs_review": confidence < 0.25,
        },
        "summary": "Customer reports a card payment failure and asks for billing help.",
        "questions": [
            "Which payment method and bank were used?",
            "What exact error code is shown during payment?",
        ],
        "draft_reply": "Hello! Please send the error code and payment time so we can check the transaction.",
        "kb_refs": [
            {
                "kb_id": "kb_005",
                "title": "Payment error codes",
                "url": "https://kb.example/payment-error-codes",
                "score": 0.91,
            },
            {
                "kb_id": "kb_006",
                "title": "Invoice and receipt details",
                "url": "https://kb.example/invoice-receipt",
                "score": 0.74,
            },
        ],
    }


def persist_structured_triage_result(
    *,
    ticket_id: str,
    message_id: str,
    predicted_dept_id: str,
    alternative_dept_ids: list[str] | None = None,
    job_id: str | None = None,
    confidence: float = 0.87,
) -> str:
    from app.db import get_session
    from app.repositories import complete_triage_job, save_triage_run

    agent_card = make_agent_card(
        predicted_dept_id=predicted_dept_id,
        alternative_dept_ids=alternative_dept_ids,
        confidence=confidence,
    )

    session = get_session()
    try:
        run = save_triage_run(
            session,
            ticket_id=ticket_id,
            message_id=message_id,
            model="pytest-structured-llm",
            prompt_version="pytest_triage_v1",
            llm_output={"source": "pytest", "structured": True},
            agent_card=agent_card,
            confidence=confidence,
        )
        if job_id:
            complete_triage_job(session, job_id)
        session.commit()
        return str(run.id)
    finally:
        session.close()


def mark_triage_job_processing_for_test(job_id: str) -> None:
    from app.db import get_session
    from app.models import TriageJob
    from app.utils import utcnow

    session = get_session()
    try:
        job = session.get(TriageJob, job_id)
        assert job is not None, f"Triage job not found: {job_id}"
        job.status = "processing"
        job.started_at = utcnow()
        job.worker_id = "pytest-triage-worker"
        job.attempt_count = int(job.attempt_count or 0) + 1
        session.commit()
    finally:
        session.close()


def complete_triage_job_for_test(job_id: str) -> None:
    from app.db import get_session
    from app.repositories import complete_triage_job

    session = get_session()
    try:
        complete_triage_job(session, job_id)
        session.commit()
    finally:
        session.close()
