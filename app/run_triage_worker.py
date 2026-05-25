from __future__ import annotations

import logging
import socket
import time
from typing import Any

from app.config import TriageWorkerConfig
from app.db import get_session
from app.repositories import (
    build_ticket_context,
    claim_next_triage_job,
    complete_triage_job,
    enqueue_moderator_broadcast,
    fail_triage_job,
    requeue_stale_triage_jobs,
)
from app.triage import TriageService

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

svc = TriageService()


def build_moderator_event_payload(
        ticket_id: str,
        trigger_type: str,
        triage_out: dict[str, Any],
        context_text: str,
) -> tuple[str | None, dict[str, Any] | None]:
    agent_card = triage_out.get("agent_card") or {}
    summary = agent_card.get("summary") or ""
    status = triage_out.get("status")

    if trigger_type == "new_ticket":
        return (
            "new_ticket_created",
            {
                "ticket_id": ticket_id,
                "status": status,
                "summary": summary or context_text,
                "text": (
                    f"Новый тикет <code>{ticket_id}</code>\n\n"
                    f"{summary or context_text}"
                ),
            },
        )

    if trigger_type == "customer_message":
        return (
            "ticket_updated_by_customer",
            {
                "ticket_id": ticket_id,
                "status": status,
                "summary": summary or context_text,
                "text": (
                    f"Клиент ответил по тикету <code>{ticket_id}</code>\n\n"
                    f"{summary or context_text}"
                ),
            },
        )

    # На operator_message / status_change / manual_retriage
    # отдельное уведомление модератору по умолчанию не шлём.
    return None, None


def main() -> None:
    cfg = TriageWorkerConfig()
    worker_id = f"triage-worker:{socket.gethostname()}"
    logger.info("Starting triage worker: %s", worker_id)

    while True:
        session = None
        job = None

        try:
            session = get_session()
            requeued = requeue_stale_triage_jobs(
                session,
                stale_after_minutes=cfg.job_stale_after_minutes,
                limit=100,
            )
            if requeued:
                logger.info("Requeued stale triage jobs: %s", requeued)

            job = claim_next_triage_job(session, worker_id)

            if not job:
                session.commit()
                session.close()
                time.sleep(cfg.worker_poll_seconds)
                continue

            ticket_id = job.ticket_id
            message_id = job.message_id
            trigger_type = job.trigger_type

            context_text = build_ticket_context(session, ticket_id, recent_limit=8)
            session.commit()
            session.close()
            session = None

            triage_out = svc.triage_and_persist(
                ticket_id=str(ticket_id),
                message_id=str(message_id),
                message=context_text,
            )

            session = get_session()
            complete_triage_job(session, job.id)

            event_type, payload = build_moderator_event_payload(
                ticket_id=str(ticket_id),
                trigger_type=trigger_type,
                triage_out=triage_out,
                context_text=context_text,
            )

            if event_type and payload:
                enqueue_moderator_broadcast(
                    session,
                    ticket_id=ticket_id,
                    event_type=event_type,
                    payload=payload,
                    dedupe_key_prefix=f"{event_type}:{ticket_id}:{message_id}",
                )

            session.commit()
            logger.info(
                "Completed triage job %s for ticket %s (trigger=%s)",
                job.id,
                ticket_id,
                trigger_type,
            )

        except KeyboardInterrupt:
            logger.info("Triage worker interrupted, shutting down")
            break

        except Exception as e:
            logger.exception("Triage worker failed on job")

            try:
                if session:
                    session.rollback()
                    session.close()
            except Exception:
                pass

            if job is not None:
                try:
                    session = get_session()
                    fail_triage_job(session, job.id, str(e))
                    session.commit()
                    session.close()
                except Exception:
                    logger.exception("Failed to mark triage job as failed")

            time.sleep(cfg.worker_poll_seconds)

        finally:
            try:
                if session:
                    session.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
