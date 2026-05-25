from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any
import hashlib
import json

from sqlalchemy import and_, delete, select
from sqlalchemy.orm import Session

from app.models import (
    Department,
    Identity,
    KBArticle,
    KBChunk,
    Operator,
    OutboxEvent,
    RoutingFeedback,
    TelegramOperatorLink,
    TelegramUserLink,
    Ticket,
    TicketAssignment,
    TicketMessage,
    TriageRun,
    VectorIndexItem,
    TriageJob,
    IndexJob,
    EmailDelivery,
)
from app.security import hash_password
from app.utils import normalize_text, sha256_hex, utcnow

SESSION_TIMEOUT_MIN = 30


def _to_uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def make_outbox_dedupe_key(
        *,
        event_type: str,
        target_bot: str,
        target_chat_id: str | int,
        aggregate_id: uuid.UUID | str | None,
        payload: dict[str, Any] | None = None,
) -> str:
    stable_payload = payload or {}
    payload_json = json.dumps(stable_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    raw = f"{event_type}|{target_bot}|{target_chat_id}|{aggregate_id or '-'}|{payload_json}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def lock_ticket_routing_by_operator(
        session: Session,
        ticket_id: uuid.UUID | str,
        *,
        operator_id: uuid.UUID | str | None = None,
        dept_id: str | None = None,
        reason: str | None = None,
) -> Ticket:
    ticket_uuid = _to_uuid(ticket_id)
    ticket = session.get(Ticket, ticket_uuid)
    if not ticket:
        raise ValueError(f"Ticket not found: {ticket_id}")

    meta = dict(ticket.meta or {})
    meta["routing_locked_by_operator"] = True
    meta["routing_locked_at"] = utcnow().isoformat()
    if operator_id:
        meta["routing_locked_by_operator_id"] = str(operator_id)
    if dept_id:
        meta["routing_locked_dept_id"] = dept_id
    if reason:
        meta["routing_lock_reason"] = reason

    ticket.meta = meta
    ticket.last_activity_at = utcnow()
    session.flush()
    return ticket


def unlock_ticket_routing(
        session: Session,
        ticket_id: uuid.UUID | str,
) -> Ticket:
    ticket_uuid = _to_uuid(ticket_id)
    ticket = session.get(Ticket, ticket_uuid)
    if not ticket:
        raise ValueError(f"Ticket not found: {ticket_id}")

    meta = dict(ticket.meta or {})
    meta["routing_locked_by_operator"] = False
    meta["routing_unlocked_at"] = utcnow().isoformat()
    ticket.meta = meta
    ticket.last_activity_at = utcnow()
    session.flush()
    return ticket


def is_ticket_routing_locked(ticket: Ticket | None) -> bool:
    if not ticket:
        return False
    meta = dict(ticket.meta or {})
    return bool(meta.get("routing_locked_by_operator", False))


def upsert_departments(session: Session, departments: list[dict[str, Any]]) -> None:
    now = utcnow()
    for d in departments:
        dept_id = d.get("dept_id")
        if not dept_id:
            continue
        escalation_email = d.get("escalation_email", d.get("email", d.get("support_email")))
        existing = session.get(Department, dept_id)
        scope_in = d.get("scope_in", [])
        scope_out = d.get("scope_out", [])
        if isinstance(scope_in, list):
            scope_in = "; ".join(scope_in)
        if isinstance(scope_out, list):
            scope_out = "; ".join(scope_out)
        if existing:
            existing.name = d.get("name", existing.name)
            existing.short_desc = d.get("short_desc", existing.short_desc)
            existing.scope_in = scope_in if scope_in is not None else existing.scope_in
            existing.scope_out = scope_out if scope_out is not None else existing.scope_out
            if "escalation_email" in d or "email" in d or "support_email" in d:
                existing.escalation_email = escalation_email or None
            existing.keywords = d.get("keywords", existing.keywords) or []
            existing.example_requests = d.get("example_requests", existing.example_requests) or []
            existing.priority = d.get("priority", existing.priority)
            existing.updated_at = now
        else:
            session.add(
                Department(
                    dept_id=dept_id,
                    name=d.get("name", ""),
                    short_desc=d.get("short_desc"),
                    escalation_email=escalation_email or None,
                    scope_in=scope_in,
                    scope_out=scope_out,
                    keywords=d.get("keywords", []) or [],
                    example_requests=d.get("example_requests", []) or [],
                    priority=d.get("priority"),
                    is_active=True,
                    updated_at=now,
                )
            )


def upsert_kb_articles(session: Session, articles: list[dict[str, Any]]) -> None:
    now = utcnow()
    for a in articles:
        kb_id = a.get("id") or a.get("kb_id")
        if not kb_id:
            continue
        existing = session.get(KBArticle, kb_id)
        if existing:
            existing.title = a.get("title", existing.title)
            existing.url = a.get("url", existing.url)
            existing.text = a.get("text", existing.text)
            existing.tags = a.get("tags", existing.tags) or []
            existing.updated_at = now
        else:
            session.add(
                KBArticle(
                    kb_id=kb_id,
                    title=a.get("title", ""),
                    url=a.get("url", ""),
                    text=a.get("text", ""),
                    tags=a.get("tags", []) or [],
                    source="seed",
                    is_active=True,
                    updated_at=now,
                    created_at=now,
                )
            )


def ensure_operator(session: Session, email: str, password: str, display_name: str, role: str = "admin") -> Operator:
    op = session.execute(select(Operator).where(Operator.email == email)).scalars().first()
    now = utcnow()
    if op:
        if password:
            op.password_hash = hash_password(password)
            op.password_updated_at = now
        if display_name:
            op.display_name = display_name
        if role:
            op.role = role
        return op
    op = Operator(
        email=email,
        display_name=display_name,
        role=role,
        password_hash=hash_password(password),
        password_updated_at=now,
        is_active=True,
        created_at=now,
        meta={},
    )
    session.add(op)
    return op


def upsert_identity(session: Session, channel: str, integration_id: str, sender_ref: str,
                    metadata: dict | None = None) -> Identity:
    h = sha256_hex(normalize_text(sender_ref).lower())
    row = session.execute(
        select(Identity).where(
            and_(
                Identity.channel == channel,
                Identity.integration_id == integration_id,
                Identity.sender_ref_hash == h,
            )
        )
    ).scalars().first()
    now = utcnow()
    if row:
        row.last_seen_at = now
        return row
    row = Identity(
        channel=channel,
        integration_id=integration_id,
        sender_ref=sender_ref,
        sender_ref_hash=h,
        first_seen_at=now,
        last_seen_at=now,
        meta=metadata or {},
    )
    session.add(row)
    session.flush()
    return row


def create_ticket(session: Session, identity_id: uuid.UUID | str, channel: str, integration_id: str) -> Ticket:
    identity_uuid = _to_uuid(identity_id)
    now = utcnow()
    ticket = Ticket(
        identity_id=identity_uuid,
        channel=channel,
        integration_id=integration_id,
        status="new",
        created_at=now,
        received_at=now,
        last_activity_at=now,
        meta={},
    )
    session.add(ticket)
    session.flush()
    return ticket


def resolve_or_create_ticket(session: Session, identity_id: uuid.UUID | str, channel: str,
                             integration_id: str) -> Ticket:
    identity_uuid = _to_uuid(identity_id)
    now = utcnow()
    cutoff = now - timedelta(minutes=SESSION_TIMEOUT_MIN)
    ticket = session.execute(
        select(Ticket)
        .where(
            and_(
                Ticket.identity_id == identity_uuid,
                Ticket.channel == channel,
                Ticket.integration_id == integration_id,
                Ticket.status.in_(["new", "in_progress", "waiting_customer", "waiting_department"]),
                Ticket.last_activity_at >= cutoff,
            )
        )
        .order_by(Ticket.last_activity_at.desc())
    ).scalars().first()
    if ticket:
        return ticket
    return create_ticket(session, identity_uuid, channel, integration_id)


def get_ticket(session: Session, ticket_id: uuid.UUID | str) -> Ticket | None:
    return session.get(Ticket, _to_uuid(ticket_id))


def list_tickets(
        session: Session,
        statuses: list[str] | None = None,
        assigned_dept_id: str | None = None,
        assigned_operator_id: str | None = None,
        limit: int = 50,
) -> list[Ticket]:
    q = select(Ticket).order_by(Ticket.last_activity_at.desc())
    if statuses:
        q = q.where(Ticket.status.in_(statuses))
    if assigned_dept_id:
        q = q.where(Ticket.assigned_dept_id == assigned_dept_id)
    if assigned_operator_id:
        q = q.where(Ticket.assigned_operator_id == _to_uuid(assigned_operator_id))
    return session.execute(q.limit(limit)).scalars().all()


def list_user_tickets_by_telegram_user(session: Session, telegram_user_id: str | int, limit: int = 20) -> list[Ticket]:
    rows = session.execute(
        select(Ticket)
        .join(TelegramUserLink, TelegramUserLink.identity_id == Ticket.identity_id)
        .where(TelegramUserLink.telegram_user_id == str(telegram_user_id))
        .order_by(Ticket.last_activity_at.desc())
        .limit(limit)
    ).scalars().all()
    return rows


def list_ticket_messages(session: Session, ticket_id: uuid.UUID | str, ascending: bool = True) -> list[TicketMessage]:
    ticket_uuid = _to_uuid(ticket_id)
    order = TicketMessage.created_at.asc() if ascending else TicketMessage.created_at.desc()
    return session.execute(
        select(TicketMessage).where(TicketMessage.ticket_id == ticket_uuid).order_by(order)).scalars().all()


def build_ticket_context(
        session: Session,
        ticket_id: uuid.UUID | str,
        recent_limit: int = 8,
) -> str:
    ticket_uuid = _to_uuid(ticket_id)
    msgs = list_ticket_messages(session, ticket_uuid, ascending=True)
    if not msgs:
        return ""

    initial_customer_message = None
    for m in msgs:
        if m.author_type == "customer" and (m.content or "").strip():
            initial_customer_message = m.content.strip()
            break

    recent_msgs = msgs[-recent_limit:] if recent_limit > 0 else msgs

    lines: list[str] = []
    if initial_customer_message:
        lines.append("INITIAL_CUSTOMER_MESSAGE:")
        lines.append(initial_customer_message)
        lines.append("")

    lines.append("RECENT_DIALOGUE:")
    for m in recent_msgs:
        role = "customer" if m.author_type == "customer" else m.author_type
        text = (m.content or "").strip()
        if text:
            lines.append(f"[{role}] {text}")

    return "\n".join(lines).strip()


def get_latest_triage_run(session: Session, ticket_id: uuid.UUID | str) -> TriageRun | None:
    ticket_uuid = _to_uuid(ticket_id)
    return session.execute(
        select(TriageRun).where(TriageRun.ticket_id == ticket_uuid).order_by(TriageRun.triaged_at.desc())
    ).scalars().first()


def find_message_by_external_id(session: Session, channel: str, integration_id: str,
                                external_message_id: str | None) -> TicketMessage | None:
    if not external_message_id:
        return None
    return session.execute(
        select(TicketMessage).where(
            and_(
                TicketMessage.channel == channel,
                TicketMessage.integration_id == integration_id,
                TicketMessage.external_message_id == external_message_id,
            )
        )
    ).scalars().first()


def add_customer_message(
        session: Session,
        ticket_id: uuid.UUID | str,
        identity_id: uuid.UUID | str,
        channel: str,
        integration_id: str,
        content: str,
        external_message_id: str | None = None,
        external_thread_id: str | None = None,
        metadata: dict | None = None,
) -> TicketMessage:
    existing = find_message_by_external_id(session, channel, integration_id, external_message_id)
    if existing:
        return existing
    now = utcnow()
    ticket_uuid = _to_uuid(ticket_id)
    identity_uuid = _to_uuid(identity_id)
    msg = TicketMessage(
        ticket_id=ticket_uuid,
        identity_id=identity_uuid,
        operator_id=None,
        author_type="customer",
        content=content,
        channel=channel,
        integration_id=integration_id,
        external_message_id=external_message_id,
        external_thread_id=external_thread_id,
        sent_at=now,
        received_at=now,
        created_at=now,
        attachments=[],
        meta=metadata or {},
    )
    session.add(msg)
    ticket = session.get(Ticket, ticket_uuid)
    if ticket:
        ticket.last_activity_at = now
    session.flush()
    return msg


def add_operator_message(
        session: Session,
        ticket_id: uuid.UUID | str,
        operator_id: uuid.UUID | str | None,
        content: str,
        author_type: str = "agent",
        external_message_id: str | None = None,
        external_thread_id: str | None = None,
        metadata: dict | None = None,
) -> TicketMessage:
    ticket_uuid = _to_uuid(ticket_id)
    now = utcnow()
    msg = TicketMessage(
        ticket_id=ticket_uuid,
        identity_id=None,
        operator_id=_to_uuid(operator_id) if operator_id else None,
        author_type=author_type,
        content=content,
        channel="internal",
        integration_id="moderator_bot",
        external_message_id=external_message_id,
        external_thread_id=external_thread_id,
        sent_at=now,
        received_at=now,
        created_at=now,
        attachments=[],
        meta=metadata or {},
    )
    session.add(msg)
    ticket = session.get(Ticket, ticket_uuid)
    if ticket:
        ticket.last_activity_at = now
    session.flush()
    return msg


def update_ticket_status(session: Session, ticket_id: uuid.UUID | str, status_value: str) -> Ticket:
    ticket = session.get(Ticket, _to_uuid(ticket_id))
    if not ticket:
        raise ValueError("Ticket not found")
    ticket.status = status_value
    ticket.last_activity_at = utcnow()
    session.flush()
    return ticket


def save_ticket_assignment(
        session: Session,
        ticket_id: uuid.UUID | str,
        assigned_dept_id: str | None,
        assigned_operator_id: uuid.UUID | str | None,
        changed_by_operator_id: uuid.UUID | str | None,
        reason: str | None = None,
) -> TicketAssignment:
    ticket_uuid = _to_uuid(ticket_id)
    assignment = TicketAssignment(
        ticket_id=ticket_uuid,
        assigned_dept_id=assigned_dept_id,
        assigned_operator_id=_to_uuid(assigned_operator_id) if assigned_operator_id else None,
        changed_by_operator_id=_to_uuid(changed_by_operator_id) if changed_by_operator_id else None,
        reason=reason,
        created_at=utcnow(),
    )
    session.add(assignment)
    ticket = session.get(Ticket, ticket_uuid)
    if ticket:
        ticket.assigned_dept_id = assigned_dept_id
        ticket.assigned_operator_id = _to_uuid(assigned_operator_id) if assigned_operator_id else None
        ticket.last_activity_at = utcnow()
    session.flush()
    return assignment


def save_routing_feedback(
        session: Session,
        ticket_id: uuid.UUID | str,
        triage_run_id: uuid.UUID | str,
        operator_id: uuid.UUID | str | None,
        dept_final_id: str | None,
        was_rerouted: bool = False,
        comment: str | None = None,
        quality_score: int | None = None,
) -> RoutingFeedback:
    row = RoutingFeedback(
        ticket_id=_to_uuid(ticket_id),
        triage_run_id=_to_uuid(triage_run_id),
        operator_id=_to_uuid(operator_id) if operator_id else None,
        dept_final_id=dept_final_id,
        was_rerouted=was_rerouted,
        comment=comment,
        quality_score=quality_score,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def save_triage_run(
        session: Session,
        ticket_id: uuid.UUID | str,
        message_id: uuid.UUID | str,
        *,
        model: str,
        prompt_version: str,
        llm_output: dict[str, Any] | None,
        agent_card: dict[str, Any],
        confidence: float | None,
) -> TriageRun:
    ticket_uuid = _to_uuid(ticket_id)
    message_uuid = _to_uuid(message_id)
    routing = agent_card.get("routing") or {}
    dept_top3 = routing.get("top3") or []
    dept_pred_id = None
    if dept_top3 and isinstance(dept_top3[0], dict):
        dept_pred_id = dept_top3[0].get("dept_id")

    row = TriageRun(
        ticket_id=ticket_uuid,
        message_id=message_uuid,
        model=model,
        prompt_version=prompt_version,
        language=agent_card.get("language", "ru"),
        dept_pred_id=dept_pred_id,
        dept_top3=dept_top3 or [],
        confidence=confidence,
        summary=agent_card.get("summary"),
        questions=agent_card.get("questions") or [],
        draft_reply=agent_card.get("draft_reply"),
        kb_refs=agent_card.get("kb_refs") or [],
        raw_llm_output=llm_output or {},
        triaged_at=utcnow(),
    )
    session.add(row)

    ticket = session.get(Ticket, ticket_uuid)
    if ticket:
        locked = is_ticket_routing_locked(ticket)

        if dept_pred_id and not locked:
            ticket.assigned_dept_id = dept_pred_id

        ticket.last_activity_at = utcnow()

    session.flush()
    return row


def replace_kb_chunks(session: Session, items: list[dict[str, Any]]) -> None:
    session.execute(delete(KBChunk))
    now = utcnow()
    for item in items:
        session.add(
            KBChunk(
                kb_id=item["kb_id"],
                chunk_index=item["chunk_index"],
                chunk_text=item["chunk_text"],
                token_count=item.get("token_count"),
                meta=item.get("metadata", {}),
                created_at=now,
            )
        )


def clear_vector_index(session: Session, index_name: str) -> None:
    session.execute(delete(VectorIndexItem).where(VectorIndexItem.index_name == index_name))


def create_email_delivery(
        session: Session,
        *,
        ticket_id: uuid.UUID | str,
        dept_id: str | None,
        operator_id: uuid.UUID | str | None,
        delivery_mode: str,
        provider: str | None,
        status: str,
        to_email: str | None,
        from_email: str | None,
        subject: str | None,
        body: str | None,
        payload: dict[str, Any] | None = None,
        error: str | None = None,
) -> EmailDelivery:
    row = EmailDelivery(
        ticket_id=_to_uuid(ticket_id),
        dept_id=dept_id,
        requested_by_operator_id=_to_uuid(operator_id) if operator_id else None,
        delivery_mode=delivery_mode,
        provider=provider,
        status=status,
        to_email=to_email,
        from_email=from_email,
        subject=subject,
        body=body,
        last_error=error,
        payload=payload or {},
        created_at=utcnow(),
        sent_at=None,
    )
    session.add(row)
    session.flush()
    return row


def mark_email_delivery_sent(
        session: Session,
        delivery_id: uuid.UUID | str,
        *,
        provider_message_id: str | None = None,
) -> EmailDelivery | None:
    row = session.get(EmailDelivery, _to_uuid(delivery_id))
    if not row:
        return None
    row.status = "sent"
    row.provider_message_id = provider_message_id
    row.last_error = None
    row.sent_at = utcnow()
    session.flush()
    return row


def mark_email_delivery_failed(
        session: Session,
        delivery_id: uuid.UUID | str,
        *,
        status: str = "failed",
        error: str | None = None,
) -> EmailDelivery | None:
    row = session.get(EmailDelivery, _to_uuid(delivery_id))
    if not row:
        return None
    row.status = status
    row.last_error = (error or "")[:4000] if error else None
    session.flush()
    return row


def upsert_telegram_user_link(
        session: Session,
        identity_id: uuid.UUID | str,
        channel: str,
        integration_id: str,
        sender_ref: str,
        telegram_user_id: str | int,
        telegram_chat_id: str | int,
) -> TelegramUserLink:
    identity_uuid = _to_uuid(identity_id)
    row = session.execute(
        select(TelegramUserLink).where(TelegramUserLink.identity_id == identity_uuid)).scalars().first()
    now = utcnow()
    if row:
        row.channel = channel
        row.integration_id = integration_id
        row.sender_ref = sender_ref
        row.telegram_user_id = str(telegram_user_id)
        row.telegram_chat_id = str(telegram_chat_id)
        row.is_active = True
        row.updated_at = now
        session.flush()
        return row
    row = TelegramUserLink(
        identity_id=identity_uuid,
        channel=channel,
        integration_id=integration_id,
        sender_ref=sender_ref,
        telegram_user_id=str(telegram_user_id),
        telegram_chat_id=str(telegram_chat_id),
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def upsert_telegram_operator_link(
        session: Session,
        operator_id: uuid.UUID | str,
        telegram_user_id: str | int,
        telegram_chat_id: str | int,
) -> TelegramOperatorLink:
    operator_uuid = _to_uuid(operator_id)
    row = session.execute(
        select(TelegramOperatorLink).where(TelegramOperatorLink.operator_id == operator_uuid)).scalars().first()
    now = utcnow()
    if row:
        row.telegram_user_id = str(telegram_user_id)
        row.telegram_chat_id = str(telegram_chat_id)
        row.is_active = True
        row.updated_at = now
        session.flush()
        return row
    row = TelegramOperatorLink(
        operator_id=operator_uuid,
        telegram_user_id=str(telegram_user_id),
        telegram_chat_id=str(telegram_chat_id),
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def list_active_operator_links(session: Session) -> list[TelegramOperatorLink]:
    return session.execute(select(TelegramOperatorLink).where(TelegramOperatorLink.is_active.is_(True))).scalars().all()


def get_user_link_for_ticket(session: Session, ticket_id: uuid.UUID | str) -> TelegramUserLink | None:
    ticket = get_ticket(session, ticket_id)
    if not ticket or not ticket.identity_id:
        return None
    return session.execute(
        select(TelegramUserLink).where(
            and_(TelegramUserLink.identity_id == ticket.identity_id, TelegramUserLink.is_active.is_(True))
        )
    ).scalars().first()


def create_outbox_event(
        session: Session,
        *,
        event_type: str,
        target_bot: str,
        target_chat_id: str | int,
        aggregate_id: uuid.UUID | str | None,
        payload: dict[str, Any],
        target_user_id: str | int | None = None,
        dedupe_key: str | None = None,
) -> OutboxEvent:
    dedupe_key = dedupe_key or make_outbox_dedupe_key(
        event_type=event_type,
        target_bot=target_bot,
        target_chat_id=target_chat_id,
        aggregate_id=aggregate_id,
        payload=payload,
    )

    existing = session.execute(
        select(OutboxEvent).where(OutboxEvent.dedupe_key == dedupe_key)
    ).scalars().first()

    if existing:
        return existing

    row = OutboxEvent(
        event_type=event_type,
        target_bot=target_bot,
        aggregate_type="ticket",
        aggregate_id=_to_uuid(aggregate_id) if aggregate_id else None,
        target_chat_id=str(target_chat_id),
        target_user_id=str(target_user_id) if target_user_id is not None else None,
        payload=payload or {},
        status="pending",
        attempts=0,
        last_error=None,
        dedupe_key=dedupe_key,
        claimed_by=None,
        claimed_at=None,
        created_at=utcnow(),
        processed_at=None,
    )
    session.add(row)
    session.flush()
    return row


def enqueue_user_event_for_ticket(
        session: Session,
        ticket_id: uuid.UUID | str,
        *,
        event_type: str,
        payload: dict[str, Any],
        dedupe_key: str | None = None,
) -> OutboxEvent | None:
    link = get_user_link_for_ticket(session, ticket_id)
    if not link:
        return None

    data = dict(payload or {})
    data.setdefault("ticket_id", str(ticket_id))

    return create_outbox_event(
        session,
        event_type=event_type,
        target_bot="user_bot",
        target_chat_id=link.telegram_chat_id,
        target_user_id=link.telegram_user_id,
        aggregate_id=ticket_id,
        payload=data,
        dedupe_key=dedupe_key,
    )


def enqueue_moderator_broadcast(
        session: Session,
        ticket_id: uuid.UUID | str,
        *,
        event_type: str,
        payload: dict[str, Any],
        dedupe_key_prefix: str | None = None,
) -> list[OutboxEvent]:
    rows: list[OutboxEvent] = []
    links = list_active_operator_links(session)

    for link in links:
        data = dict(payload or {})
        data.setdefault("ticket_id", str(ticket_id))

        dedupe_key = None
        if dedupe_key_prefix:
            dedupe_key = f"{dedupe_key_prefix}:{link.telegram_chat_id}"

        rows.append(
            create_outbox_event(
                session,
                event_type=event_type,
                target_bot="moderator_bot",
                target_chat_id=link.telegram_chat_id,
                target_user_id=link.telegram_user_id,
                aggregate_id=ticket_id,
                payload=data,
                dedupe_key=dedupe_key,
            )
        )
    return rows


def poll_outbox_events(
        session: Session,
        target_bot: str,
        limit: int = 20,
        consumer_id: str | None = None,
) -> list[OutboxEvent]:
    consumer_id = consumer_id or f"{target_bot}-consumer"

    rows = session.execute(
        select(OutboxEvent)
        .where(
            and_(
                OutboxEvent.target_bot == target_bot,
                OutboxEvent.status == "pending",
            )
        )
        .order_by(OutboxEvent.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).scalars().all()

    now = utcnow()
    for row in rows:
        row.status = "processing"
        row.claimed_by = consumer_id
        row.claimed_at = now
        row.attempts = int(row.attempts or 0) + 1

    session.flush()
    return rows


def ack_outbox_event(
        session: Session,
        event_id: uuid.UUID | str,
        *,
        success: bool = True,
        error: str | None = None,
) -> OutboxEvent | None:
    row = session.get(OutboxEvent, _to_uuid(event_id))
    if not row:
        return None

    if success:
        row.status = "sent"
        row.last_error = None
        row.processed_at = utcnow()
    else:
        row.status = "failed"
        row.last_error = error
        row.processed_at = utcnow()

    # После завершения доставки снимаем reservation-информацию.
    row.claimed_by = None
    row.claimed_at = None

    session.flush()
    return row


def requeue_stale_outbox_events(
        session: Session,
        stale_after_minutes: int = 5,
        limit: int = 100,
) -> int:
    cutoff = utcnow() - timedelta(minutes=stale_after_minutes)

    rows = session.execute(
        select(OutboxEvent)
        .where(
            and_(
                OutboxEvent.status == "processing",
                OutboxEvent.claimed_at.is_not(None),
                OutboxEvent.claimed_at < cutoff,
            )
        )
        .order_by(OutboxEvent.claimed_at.asc())
        .limit(limit)
    ).scalars().all()

    for row in rows:
        row.status = "pending"
        row.claimed_by = None
        row.claimed_at = None

    session.flush()
    return len(rows)


def create_triage_job(
        session: Session,
        ticket_id: uuid.UUID | str,
        message_id: uuid.UUID | str,
        trigger_type: str,
        priority: int = 100,
        payload: dict | None = None,
) -> TriageJob:
    row = TriageJob(
        ticket_id=_to_uuid(ticket_id),
        message_id=_to_uuid(message_id),
        trigger_type=trigger_type,
        status="pending",
        priority=priority,
        requested_at=utcnow(),
        payload=payload or {},
    )
    session.add(row)
    session.flush()
    return row


def claim_next_triage_job(session: Session, worker_id: str) -> TriageJob | None:
    row = session.execute(
        select(TriageJob)
        .where(TriageJob.status == "pending")
        .order_by(TriageJob.priority.asc(), TriageJob.requested_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalars().first()

    if not row:
        return None

    row.status = "processing"
    row.started_at = utcnow()
    row.worker_id = worker_id
    row.attempt_count += 1
    session.flush()
    return row


def complete_triage_job(session: Session, job_id: uuid.UUID | str) -> None:
    row = session.get(TriageJob, _to_uuid(job_id))
    if not row:
        return
    row.status = "completed"
    row.finished_at = utcnow()
    session.flush()


def fail_triage_job(session: Session, job_id: uuid.UUID | str, error: str) -> None:
    row = session.get(TriageJob, _to_uuid(job_id))
    if not row:
        return
    row.status = "failed"
    row.last_error = error[:4000]
    row.finished_at = utcnow()
    session.flush()


def requeue_stale_triage_jobs(
        session: Session,
        stale_after_minutes: int = 15,
        limit: int = 100,
) -> int:
    cutoff = utcnow() - timedelta(minutes=stale_after_minutes)
    rows = session.execute(
        select(TriageJob)
        .where(
            and_(
                TriageJob.status == "processing",
                TriageJob.started_at.is_not(None),
                TriageJob.started_at < cutoff,
            )
        )
        .order_by(TriageJob.started_at.asc())
        .limit(limit)
    ).scalars().all()

    for row in rows:
        row.status = "pending"
        row.worker_id = None
        row.started_at = None

    session.flush()
    return len(rows)


def create_index_job(
        session: Session,
        job_type: str = "rebuild_faiss",
        priority: int = 100,
        payload: dict | None = None,
) -> IndexJob:
    row = IndexJob(
        job_type=job_type,
        status="pending",
        priority=priority,
        requested_at=utcnow(),
        payload=payload or {},
        result={},
    )
    session.add(row)
    session.flush()
    return row


def get_latest_index_job(session: Session, job_type: str | None = None) -> IndexJob | None:
    q = select(IndexJob).order_by(IndexJob.requested_at.desc())
    if job_type:
        q = q.where(IndexJob.job_type == job_type)
    return session.execute(q.limit(1)).scalars().first()


def get_active_index_job(session: Session, job_type: str = "rebuild_faiss") -> IndexJob | None:
    return session.execute(
        select(IndexJob)
        .where(
            and_(
                IndexJob.job_type == job_type,
                IndexJob.status.in_(["pending", "processing"]),
            )
        )
        .order_by(IndexJob.priority.asc(), IndexJob.requested_at.asc())
        .limit(1)
    ).scalars().first()


def create_scheduled_index_job_if_due(
        session: Session,
        *,
        interval_minutes: int,
        job_type: str = "rebuild_faiss",
        priority: int = 200,
) -> IndexJob | None:
    if interval_minutes <= 0:
        return None

    if get_active_index_job(session, job_type=job_type):
        return None

    latest = get_latest_index_job(session, job_type=job_type)
    now = utcnow()
    if latest and latest.requested_at and latest.requested_at > now - timedelta(minutes=interval_minutes):
        return None

    return create_index_job(
        session,
        job_type=job_type,
        priority=priority,
        payload={"reason": "scheduled", "interval_minutes": interval_minutes},
    )


def claim_next_index_job(session: Session, worker_id: str) -> IndexJob | None:
    row = session.execute(
        select(IndexJob)
        .where(IndexJob.status == "pending")
        .order_by(IndexJob.priority.asc(), IndexJob.requested_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalars().first()

    if not row:
        return None

    processing = session.execute(
        select(IndexJob)
        .where(
            and_(
                IndexJob.job_type == row.job_type,
                IndexJob.status == "processing",
            )
        )
        .limit(1)
    ).scalars().first()
    if processing:
        return None

    row.status = "processing"
    row.started_at = utcnow()
    row.worker_id = worker_id
    row.attempt_count += 1
    row.last_error = None
    session.flush()
    return row


def complete_index_job(session: Session, job_id: uuid.UUID | str, result: dict | None = None) -> None:
    row = session.get(IndexJob, _to_uuid(job_id))
    if not row:
        return
    row.status = "completed"
    row.finished_at = utcnow()
    row.last_error = None
    row.result = result or {}
    session.flush()


def fail_index_job(session: Session, job_id: uuid.UUID | str, error: str) -> None:
    row = session.get(IndexJob, _to_uuid(job_id))
    if not row:
        return
    row.status = "failed"
    row.last_error = error[:4000]
    row.finished_at = utcnow()
    session.flush()


def requeue_stale_index_jobs(
        session: Session,
        stale_after_minutes: int = 30,
        limit: int = 10,
) -> int:
    cutoff = utcnow() - timedelta(minutes=stale_after_minutes)
    rows = session.execute(
        select(IndexJob)
        .where(
            and_(
                IndexJob.status == "processing",
                IndexJob.started_at.is_not(None),
                IndexJob.started_at < cutoff,
            )
        )
        .order_by(IndexJob.started_at.asc())
        .limit(limit)
    ).scalars().all()

    for row in rows:
        row.status = "pending"
        row.worker_id = None
        row.started_at = None

    session.flush()
    return len(rows)
