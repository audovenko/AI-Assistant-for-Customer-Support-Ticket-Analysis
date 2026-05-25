from __future__ import annotations

import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

_engine = None
_SessionLocal = None


def _ensure_postgres_runtime_schema() -> None:
    if _engine is None or not (DATABASE_URL or "").startswith("postgresql"):
        return

    statements = [
        """
        ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_chk
        """,
        """
        ALTER TABLE tickets
        ADD CONSTRAINT tickets_status_chk
        CHECK (status IN ('new','in_progress','waiting_customer','waiting_department','resolved','closed','spam'))
        """,
        """
        ALTER TABLE ticket_messages DROP CONSTRAINT IF EXISTS ticket_messages_author_chk
        """,
        """
        ALTER TABLE ticket_messages
        ADD CONSTRAINT ticket_messages_author_chk
        CHECK (author_type IN ('customer','agent','operator','system'))
        """,
        """
        ALTER TABLE operators DROP CONSTRAINT IF EXISTS operators_role_chk
        """,
        """
        ALTER TABLE operators
        ADD CONSTRAINT operators_role_chk
        CHECK (role IN ('agent','lead','admin'))
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS outbox_events_dedupe_uq
        ON outbox_events(dedupe_key)
        WHERE dedupe_key IS NOT NULL
        """,
        """
        ALTER TABLE departments
        ADD COLUMN IF NOT EXISTS escalation_email VARCHAR
        """,
        """
        CREATE INDEX IF NOT EXISTS outbox_events_pending_idx
        ON outbox_events(target_bot, status, created_at)
        """,
        """
        CREATE INDEX IF NOT EXISTS triage_jobs_pending_idx
        ON triage_jobs(status, priority, requested_at)
        """,
        """
        CREATE INDEX IF NOT EXISTS index_jobs_pending_idx
        ON index_jobs(status, priority, requested_at)
        """,
        """
        CREATE INDEX IF NOT EXISTS index_jobs_type_time_idx
        ON index_jobs(job_type, requested_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS email_deliveries_ticket_time_idx
        ON email_deliveries(ticket_id, created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS email_deliveries_status_time_idx
        ON email_deliveries(status, created_at DESC)
        """,
    ]

    with _engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def init_engine() -> None:
    global _engine, _SessionLocal
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set")
    if _engine is None:
        _engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
        from app.models import Base
        Base.metadata.create_all(_engine)
        _ensure_postgres_runtime_schema()
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, expire_on_commit=False,
                                     future=True)


def get_session() -> Session:
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal()
