from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.config import default_paths
from app.data_loader import load_json_list
from app.db import init_engine, get_session
from app.models import Identity, Ticket, TicketMessage, TriageRun
from app.utils import sha256_hex, normalize_text

def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def main():
    paths = default_paths()
    cases = load_json_list(paths.cases_json)
    init_engine()
    session = get_session()
    try:
        imported = 0
        for c in cases:
            ticket_id = uuid.UUID(c["ticket_id"])
            sender_ref = f"seed:{c.get('sender_id','unknown')}"
            channel = c.get("channel", "api_test")
            integration_id = c.get("integration_id", "seed")
            h = sha256_hex(normalize_text(sender_ref).lower())

            ident = session.execute(select(Identity).where(
                Identity.channel == channel,
                Identity.integration_id == integration_id,
                Identity.sender_ref_hash == h,
            )).scalars().first()
            if not ident:
                ident = Identity(
                    channel=channel,
                    integration_id=integration_id,
                    sender_ref=sender_ref,
                    sender_ref_hash=h,
                    first_seen_at=parse_iso(c["created_at"]),
                    last_seen_at=parse_iso(c["closed_at"]),
                    meta={"seed": True},
                )
                session.add(ident)
                session.flush()

            t = session.get(Ticket, ticket_id)
            if not t:
                t = Ticket(
                    id=ticket_id,
                    identity_id=ident.id,
                    channel=channel,
                    integration_id=integration_id,
                    status="resolved",
                    created_at=parse_iso(c["created_at"]),
                    received_at=parse_iso(c["received_at"]),
                    last_activity_at=parse_iso(c["closed_at"]),
                    assigned_dept_id=c.get("dept_final_id"),
                    meta={"seed_case": True},
                )
                session.add(t)

            for m in c.get("customer_messages", []):
                mid = uuid.UUID(m["message_id"])
                if not session.get(TicketMessage, mid):
                    session.add(TicketMessage(
                        id=mid, ticket_id=t.id, identity_id=ident.id, operator_id=None,
                        author_type="customer", content=m["content"],
                        channel=channel, integration_id=integration_id,
                        external_message_id=None, external_thread_id=None,
                        sent_at=parse_iso(m["sent_at"]), received_at=parse_iso(m["sent_at"]), created_at=parse_iso(m["sent_at"]),
                        attachments=[], meta={"seed": True},
                    ))

            for m in c.get("agent_messages", []):
                mid = uuid.UUID(m["message_id"])
                if not session.get(TicketMessage, mid):
                    session.add(TicketMessage(
                        id=mid, ticket_id=t.id, identity_id=None, operator_id=None,
                        author_type="system", content=m["content"],
                        channel=channel, integration_id=integration_id,
                        external_message_id=None, external_thread_id=None,
                        sent_at=parse_iso(m["sent_at"]), received_at=parse_iso(m["sent_at"]), created_at=parse_iso(m["sent_at"]),
                        attachments=[], meta={"seed_author": "agent"},
                    ))

            msg_id = uuid.UUID(c["customer_messages"][0]["message_id"]) if c.get("customer_messages") else None
            session.add(TriageRun(
                ticket_id=t.id,
                message_id=msg_id,
                model="seed",
                prompt_version="seed",
                triaged_at=parse_iso(c["received_at"]),
                language="ru",
                dept_pred_id=c.get("dept_final_id"),
                dept_top3=[{"dept_id": c.get("dept_final_id"), "score": 1.0}],
                confidence=1.0,
                summary=None,
                questions=[],
                draft_reply=None,
                kb_refs=c.get("kb_refs", []),
                raw_llm_output={"seed": True},
            ))
            imported += 1

        session.commit()
        print(f"Imported cases={imported}")
    finally:
        session.close()

if __name__ == "__main__":
    main()
