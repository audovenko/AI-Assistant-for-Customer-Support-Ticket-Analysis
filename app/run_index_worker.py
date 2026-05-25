from __future__ import annotations

import logging
import socket
import time
from typing import Any

from app.build_indexes import build_faiss_indexes_from_db
from app.config import IndexingConfig
from app.db import get_session
from app.repositories import (
    claim_next_index_job,
    complete_index_job,
    create_scheduled_index_job_if_due,
    fail_index_job,
    requeue_stale_index_jobs,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


def _mark_failed(job_id: Any, error: str) -> None:
    session = get_session()
    try:
        fail_index_job(session, job_id, error)
        session.commit()
    finally:
        session.close()


def main() -> None:
    cfg = IndexingConfig()
    worker_id = f"index-worker:{socket.gethostname()}"
    logger.info("Starting index worker: %s", worker_id)

    while True:
        session = None
        job = None
        try:
            session = get_session()
            requeued = requeue_stale_index_jobs(
                session,
                stale_after_minutes=cfg.job_stale_after_minutes,
                limit=10,
            )
            if requeued:
                logger.info("Requeued stale index jobs: %s", requeued)

            if cfg.auto_rebuild_enabled:
                scheduled = create_scheduled_index_job_if_due(
                    session,
                    interval_minutes=cfg.rebuild_interval_minutes,
                )
                if scheduled:
                    logger.info("Scheduled index rebuild job: %s", scheduled.id)

            job = claim_next_index_job(session, worker_id)
            session.commit()
            session.close()
            session = None

            if not job:
                time.sleep(cfg.worker_poll_seconds)
                continue

            if job.job_type != "rebuild_faiss":
                raise ValueError(f"Unsupported index job type: {job.job_type}")

            logger.info("Running index job %s", job.id)
            result = build_faiss_indexes_from_db()

            session = get_session()
            complete_index_job(session, job.id, result=result)
            session.commit()
            logger.info("Completed index job %s", job.id)

        except KeyboardInterrupt:
            logger.info("Index worker interrupted, shutting down")
            break

        except Exception as exc:
            logger.exception("Index worker failed")
            try:
                if session:
                    session.rollback()
                    session.close()
                    session = None
            except Exception:
                pass

            if job is not None:
                try:
                    _mark_failed(job.id, str(exc))
                except Exception:
                    logger.exception("Failed to mark index job as failed")

            time.sleep(cfg.worker_poll_seconds)

        finally:
            try:
                if session:
                    session.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
