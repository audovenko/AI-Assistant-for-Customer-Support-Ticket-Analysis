from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
import uuid

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import select

from app.auth import authenticate_operator, get_current_operator, make_token_for_operator
from app.db import get_session, init_engine
from app.email_gateway import DepartmentEmailGateway
from app.models import Department, EmailDelivery, Operator, RoutingFeedback, Ticket, TicketMessage, TriageRun, TriageJob, IndexJob
from app.repositories import (
    add_customer_message,
    add_operator_message,
    ack_outbox_event,
    create_email_delivery,
    create_ticket,
    create_triage_job,
    enqueue_user_event_for_ticket,
    get_latest_triage_run,
    get_ticket,
    list_ticket_messages,
    list_tickets,
    list_user_tickets_by_telegram_user,
    poll_outbox_events,
    resolve_or_create_ticket,
    save_routing_feedback,
    save_ticket_assignment,
    update_ticket_status,
    upsert_identity,
    upsert_telegram_operator_link,
    upsert_telegram_user_link,
    lock_ticket_routing_by_operator,
    requeue_stale_outbox_events,
    create_index_job,
    get_latest_index_job,
    mark_email_delivery_failed,
    mark_email_delivery_sent,
)
from app.schemas import (
    AgentCardOut,
    CustomerTicketMessageIn,
    DepartmentOut,
    DepartmentsOut,
    EmailDeliveriesOut,
    EmailDeliveryOut,
    IngestAcceptedOut,
    IngestIn,
    LoginIn,
    MeOut,
    ModerationDepartmentStatsOut,
    ModerationStatsOut,
    OutboxAckIn,
    OutboxAckOut,
    OutboxEventOut,
    OutboxPollOut,
    StatusOut,
    TelegramLinkOut,
    TelegramOperatorLinkIn,
    TelegramUserLinkIn,
    TicketAssignIn,
    TicketAssignOut,
    TicketEscalateIn,
    TicketEscalateOut,
    TicketMessageCreateIn,
    TicketMessageOut,
    TicketMessagesOut,
    TicketOut,
    TicketsOut,
    TicketStatusUpdateIn,
    TokenOut,
    TriageJobOut,
    IndexJobCreateIn,
    IndexJobOut,
    IndexStatusOut,
)
from app.triage import TriageService
from app.utils import utcnow

app = FastAPI(title="Support AI Backend")
svc = TriageService()
email_gateway = DepartmentEmailGateway()


@app.on_event("startup")
def _startup():
    init_engine()


@app.post("/auth/login", response_model=TokenOut)
def login(payload: LoginIn):
    op = authenticate_operator(payload.email, payload.password)
    token = make_token_for_operator(op)
    return TokenOut(access_token=token)


@app.get("/auth/me", response_model=MeOut)
def me(current: Operator = Depends(get_current_operator)):
    return MeOut(id=str(current.id), email=current.email, display_name=current.display_name, role=current.role)


@app.get("/departments", response_model=DepartmentsOut)
def get_departments(
        active_only: bool = Query(default=True),
        current: Operator = Depends(get_current_operator),
):
    session = get_session()
    try:
        q = select(Department)
        if active_only:
            q = q.where(Department.is_active.is_(True))
        rows = session.execute(q).scalars().all()
        rows = sorted(
            rows,
            key=lambda row: (
                row.priority if row.priority is not None else 9999,
                row.dept_id,
            ),
        )
        return DepartmentsOut(items=[_department_to_out(row) for row in rows])
    finally:
        session.close()


def _parse_uuid(raw: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid {field_name}")


def _ticket_to_out(session, ticket) -> TicketOut:
    latest_msg = session.execute(
        select(TicketMessage).where(TicketMessage.ticket_id == ticket.id).order_by(TicketMessage.created_at.desc())
    ).scalars().first()
    latest_tr = get_latest_triage_run(session, ticket.id)
    latest_job = session.execute(
        select(TriageJob)
        .where(TriageJob.ticket_id == ticket.id)
        .order_by(TriageJob.requested_at.desc())
    ).scalars().first()
    triage_state, is_stale = _agent_card_triage_state(latest_msg, latest_tr, latest_job)
    return TicketOut(
        id=str(ticket.id),
        status=ticket.status,
        channel=ticket.channel,
        integration_id=ticket.integration_id,
        created_at=ticket.created_at,
        last_activity_at=ticket.last_activity_at,
        assigned_dept_id=ticket.assigned_dept_id,
        assigned_operator_id=str(ticket.assigned_operator_id) if ticket.assigned_operator_id else None,
        latest_message_id=str(latest_msg.id) if latest_msg else None,
        latest_message_preview=(latest_msg.content[:200] if latest_msg and latest_msg.content else None),
        triage_run_id=str(latest_tr.id) if latest_tr else None,
        triage_state=triage_state,
        is_stale=is_stale,
        summary=(latest_tr.summary if latest_tr else None),
        confidence=(float(latest_tr.confidence) if latest_tr and latest_tr.confidence is not None else None),
        needs_review=(float(
            latest_tr.confidence or 0.0) < svc.retrieval_cfg.needs_review_conf_threshold) if latest_tr else True,
    )


def _message_to_out(message) -> TicketMessageOut:
    return TicketMessageOut(
        id=str(message.id),
        ticket_id=str(message.ticket_id),
        identity_id=str(message.identity_id) if message.identity_id else None,
        operator_id=str(message.operator_id) if message.operator_id else None,
        author_type=message.author_type,
        content=message.content,
        channel=message.channel,
        integration_id=message.integration_id,
        external_message_id=message.external_message_id,
        external_thread_id=message.external_thread_id,
        created_at=message.created_at,
        sent_at=message.sent_at,
        received_at=message.received_at,
        metadata=message.meta or {},
    )


def _outbox_to_out(row) -> OutboxEventOut:
    return OutboxEventOut(
        id=str(row.id),
        event_type=row.event_type,
        target_bot=row.target_bot,
        ticket_id=str(row.aggregate_id) if row.aggregate_id else None,
        target_user_id=row.target_user_id,
        target_chat_id=row.target_chat_id,
        payload=row.payload or {},
        created_at=row.created_at,
    )


def _triage_job_to_out(row: TriageJob) -> TriageJobOut:
    return TriageJobOut(
        id=str(row.id),
        ticket_id=str(row.ticket_id),
        message_id=str(row.message_id),
        trigger_type=row.trigger_type,
        status=row.status,
        attempt_count=row.attempt_count,
        requested_at=row.requested_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        last_error=row.last_error,
    )


def _agent_card_triage_state(
        latest_msg: TicketMessage | None,
        latest_tr: TriageRun | None,
        latest_job: TriageJob | None,
) -> tuple[str, bool]:
    if not latest_tr:
        if latest_job and latest_job.status in {"pending", "processing", "failed"}:
            return latest_job.status, False
        return "not_started", False

    is_stale = bool(
        latest_msg
        and latest_tr.message_id
        and latest_tr.message_id != latest_msg.id
    )
    if not is_stale:
        return "ready", False

    if latest_job and latest_job.status in {"pending", "processing", "failed"}:
        return f"stale_{latest_job.status}", True
    return "stale", True


def _index_job_to_out(row: IndexJob) -> IndexJobOut:
    return IndexJobOut(
        id=str(row.id),
        job_type=row.job_type,
        status=row.status,
        attempt_count=row.attempt_count,
        priority=row.priority,
        requested_at=row.requested_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        last_error=row.last_error,
        worker_id=row.worker_id,
        payload=row.payload or {},
        result=row.result or {},
    )


def _index_status_to_out(row: IndexJob | None) -> IndexStatusOut:
    status_data = svc.index_status()
    return IndexStatusOut(
        latest_job=_index_job_to_out(row) if row else None,
        index_signature=status_data["disk_index_signature"],
        loaded_index_signature=status_data["loaded_index_signature"],
        loaded=status_data["loaded"],
        in_memory_matches_disk=status_data["in_memory_matches_disk"],
        last_reload_at=status_data["last_reload_at"],
        last_reload_error=status_data["last_reload_error"],
        reload_count=status_data["reload_count"],
    )


def _email_delivery_to_out(row: EmailDelivery) -> EmailDeliveryOut:
    return EmailDeliveryOut(
        id=str(row.id),
        ticket_id=str(row.ticket_id),
        dept_id=row.dept_id,
        requested_by_operator_id=str(row.requested_by_operator_id) if row.requested_by_operator_id else None,
        delivery_mode=row.delivery_mode,
        provider=row.provider,
        status=row.status,
        to_email=row.to_email,
        from_email=row.from_email,
        subject=row.subject,
        provider_message_id=row.provider_message_id,
        last_error=row.last_error,
        created_at=row.created_at,
        sent_at=row.sent_at,
    )


def _department_to_out(row: Department) -> DepartmentOut:
    return DepartmentOut(
        dept_id=row.dept_id,
        name=row.name,
        short_desc=row.short_desc,
        escalation_email=row.escalation_email,
        scope_in=row.scope_in,
        scope_out=row.scope_out,
        keywords=row.keywords or [],
        example_requests=row.example_requests or [],
        priority=row.priority,
        is_active=row.is_active,
        updated_at=row.updated_at,
    )


def _round_ratio(numerator: int | float, denominator: int | float) -> float:
    if not denominator:
        return 0.0
    return round(float(numerator) / float(denominator), 4)


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def _latest_ticket_message(session, ticket_id: uuid.UUID) -> TicketMessage | None:
    return session.execute(
        select(TicketMessage)
        .where(TicketMessage.ticket_id == ticket_id)
        .order_by(TicketMessage.created_at.desc())
    ).scalars().first()


def _latest_ticket_triage_job(session, ticket_id: uuid.UUID) -> TriageJob | None:
    return session.execute(
        select(TriageJob)
        .where(TriageJob.ticket_id == ticket_id)
        .order_by(TriageJob.requested_at.desc())
    ).scalars().first()


def _latest_ticket_triage_run(session, ticket_id: uuid.UUID) -> TriageRun | None:
    return session.execute(
        select(TriageRun)
        .where(TriageRun.ticket_id == ticket_id)
        .order_by(TriageRun.triaged_at.desc())
    ).scalars().first()


def _resolve_escalation_department_stub(payload: TicketEscalateIn, ticket, latest_tr) -> str | None:
    # Routing-decision pipeline is intentionally not connected yet.
    return payload.dept_id


@app.post("/telegram/user-link", response_model=TelegramLinkOut)
def register_user_link(payload: TelegramUserLinkIn):
    session = get_session()
    try:
        identity = upsert_identity(session, payload.channel, payload.integration_id, payload.sender_ref)
        upsert_telegram_user_link(
            session,
            identity.id,
            payload.channel,
            payload.integration_id,
            payload.sender_ref,
            payload.telegram_user_id,
            payload.telegram_chat_id,
        )
        session.commit()
        return TelegramLinkOut(registered=True)
    finally:
        session.close()


@app.post("/telegram/operator-link", response_model=TelegramLinkOut)
def register_operator_link(payload: TelegramOperatorLinkIn, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        upsert_telegram_operator_link(session, current.id, payload.telegram_user_id, payload.telegram_chat_id)
        session.commit()
        return TelegramLinkOut(registered=True)
    finally:
        session.close()


@app.get("/telegram/user-tickets", response_model=TicketsOut)
def get_user_tickets(telegram_user_id: str, limit: int = Query(default=20, ge=1, le=100)):
    session = get_session()
    try:
        rows = list_user_tickets_by_telegram_user(session, telegram_user_id, limit)
        return TicketsOut(items=[_ticket_to_out(session, row) for row in rows])
    finally:
        session.close()


@app.get("/outbox/poll", response_model=OutboxPollOut)
def poll_outbox(
        target_bot: str = Query(...),
        limit: int = Query(default=20, ge=1, le=100),
        consumer_id: str | None = Query(default=None),
):
    if target_bot not in {"user_bot", "moderator_bot"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported target_bot")

    session = get_session()
    try:
        requeue_stale_outbox_events(session, stale_after_minutes=5, limit=100)
        rows = poll_outbox_events(session, target_bot, limit, consumer_id=consumer_id)
        session.commit()
        return OutboxPollOut(items=[_outbox_to_out(row) for row in rows])
    finally:
        session.close()


@app.post("/outbox/{event_id}/ack", response_model=OutboxAckOut)
def ack_outbox(event_id: str, payload: OutboxAckIn):
    session = get_session()
    try:
        row = ack_outbox_event(session, event_id, success=payload.success, error=payload.error)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outbox event not found")
        session.commit()
        return OutboxAckOut(id=str(row.id), status=row.status)
    finally:
        session.close()


@app.post("/ingest/message", response_model=IngestAcceptedOut)
def ingest_message(payload: IngestIn):
    session = get_session()
    try:
        identity = upsert_identity(session, payload.channel, payload.integration_id, payload.sender_ref)
        upsert_telegram_user_link(
            session,
            identity.id,
            payload.channel,
            payload.integration_id,
            payload.sender_ref,
            payload.sender_ref,
            payload.external_thread_id or payload.sender_ref,
        )
        if payload.force_new_ticket:
            ticket = create_ticket(session, identity.id, payload.channel, payload.integration_id)
        else:
            ticket = resolve_or_create_ticket(session, identity.id, payload.channel, payload.integration_id)
        if ticket.status == "waiting_customer":
            ticket.status = "in_progress"
        message = add_customer_message(
            session,
            ticket.id,
            identity.id,
            payload.channel,
            payload.integration_id,
            payload.content,
            payload.external_message_id,
            payload.external_thread_id,
        )
        job = create_triage_job(
            session,
            ticket_id=ticket.id,
            message_id=message.id,
            trigger_type="new_ticket" if payload.force_new_ticket else "customer_message",
            priority=50 if payload.force_new_ticket else 100,
        )
        session.commit()
        return IngestAcceptedOut(
            ticket_id=str(ticket.id),
            message_id=str(message.id),
            triage_job_id=str(job.id),
            status=ticket.status,
            triage_status="pending",
        )
    finally:
        session.close()


@app.post("/tickets/{ticket_id}/customer-message", response_model=IngestAcceptedOut)
def add_customer_ticket_message(ticket_id: str, payload: CustomerTicketMessageIn):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        identity = upsert_identity(session, payload.channel, payload.integration_id, payload.sender_ref)
        upsert_telegram_user_link(
            session,
            identity.id,
            payload.channel,
            payload.integration_id,
            payload.sender_ref,
            payload.sender_ref,
            payload.external_thread_id or payload.sender_ref,
        )
        if ticket.identity_id and ticket.identity_id != identity.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ticket does not belong to sender")

        msg = add_customer_message(
            session,
            ticket.id,
            identity.id,
            payload.channel,
            payload.integration_id,
            payload.content,
            payload.external_message_id,
            payload.external_thread_id,
        )
        ticket.status = "in_progress"
        job = create_triage_job(
            session,
            ticket_id=ticket.id,
            message_id=msg.id,
            trigger_type="customer_message",
            priority=80,
        )
        session.commit()
        return IngestAcceptedOut(
            ticket_id=str(ticket.id),
            message_id=str(msg.id),
            triage_job_id=str(job.id),
            status=ticket.status,
            triage_status="pending",
        )
    finally:
        session.close()


@app.get("/triage-jobs/{job_id}", response_model=TriageJobOut)
def get_triage_job(job_id: str, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        job_uuid = _parse_uuid(job_id, "job_id")
        row = session.get(TriageJob, job_uuid)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Triage job not found")
        return _triage_job_to_out(row)
    finally:
        session.close()


@app.post("/index-jobs/rebuild", response_model=IndexJobOut)
def create_index_rebuild_job(payload: IndexJobCreateIn, current: Operator = Depends(get_current_operator)):
    if payload.job_type != "rebuild_faiss":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported index job type")

    session = get_session()
    try:
        row = create_index_job(
            session,
            job_type=payload.job_type,
            priority=payload.priority,
            payload=payload.payload or {"reason": "manual"},
        )
        session.commit()
        return _index_job_to_out(row)
    finally:
        session.close()


@app.get("/index-jobs/latest", response_model=IndexStatusOut)
def get_latest_index_status(current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        row = get_latest_index_job(session, job_type="rebuild_faiss")
        return _index_status_to_out(row)
    finally:
        session.close()


@app.post("/indexes/reload", response_model=IndexStatusOut)
def reload_indexes(current: Operator = Depends(get_current_operator)):
    try:
        svc.refresh_indexes(force=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to reload FAISS indexes: {exc}",
        )

    session = get_session()
    try:
        row = get_latest_index_job(session, job_type="rebuild_faiss")
        return _index_status_to_out(row)
    finally:
        session.close()


@app.get("/index-jobs/{job_id}", response_model=IndexJobOut)
def get_index_job(job_id: str, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        job_uuid = _parse_uuid(job_id, "job_id")
        row = session.get(IndexJob, job_uuid)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Index job not found")
        return _index_job_to_out(row)
    finally:
        session.close()


@app.get("/tickets", response_model=TicketsOut)
def get_tickets(
        statuses: str | None = Query(default=None, description="Comma-separated statuses"),
        assigned_dept_id: str | None = None,
        assigned_operator_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        current: Operator = Depends(get_current_operator),
):
    session = get_session()
    try:
        status_list = [s.strip() for s in statuses.split(",") if s.strip()] if statuses else None
        rows = list_tickets(session, status_list, assigned_dept_id, assigned_operator_id, limit)
        items = [_ticket_to_out(session, row) for row in rows]
        return TicketsOut(items=items)
    finally:
        session.close()


@app.get("/stats/moderation", response_model=ModerationStatsOut)
def get_moderation_stats(
        days: int = Query(default=30, ge=0, le=3650, description="0 means all time"),
        current: Operator = Depends(get_current_operator),
):
    generated_at = utcnow()
    since = generated_at - timedelta(days=days) if days else None
    session = get_session()
    try:
        departments = session.execute(select(Department).order_by(Department.priority.asc(), Department.dept_id.asc())).scalars().all()
        dept_names = {row.dept_id: row.name for row in departments}
        dept_stats: dict[str, dict[str, object]] = {
            row.dept_id: {
                "dept_id": row.dept_id,
                "name": row.name,
                "predicted_count": 0,
                "final_count": 0,
                "feedback_total": 0,
                "accepted_count": 0,
                "rerouted_count": 0,
                "confidence_values": [],
                "quality_values": [],
            }
            for row in departments
        }

        def ensure_dept(dept_id: str | None) -> dict[str, object] | None:
            if not dept_id:
                return None
            if dept_id not in dept_stats:
                dept_stats[dept_id] = {
                    "dept_id": dept_id,
                    "name": dept_names.get(dept_id),
                    "predicted_count": 0,
                    "final_count": 0,
                    "feedback_total": 0,
                    "accepted_count": 0,
                    "rerouted_count": 0,
                    "confidence_values": [],
                    "quality_values": [],
                }
            return dept_stats[dept_id]

        ticket_stmt = select(Ticket)
        if since:
            ticket_stmt = ticket_stmt.where(Ticket.created_at >= since)
        tickets = session.execute(ticket_stmt).scalars().all()

        tickets_by_status = Counter(ticket.status for ticket in tickets)
        active_tickets = sum(1 for ticket in tickets if ticket.status not in {"resolved", "closed"})
        closed_tickets = sum(1 for ticket in tickets if ticket.status == "closed")

        triage_state_counts: Counter[str] = Counter()
        latest_runs: list[TriageRun] = []
        confidence_values: list[float] = []
        needs_review_count = 0
        current_route_comparison_total = 0
        current_route_match_count = 0

        for ticket in tickets:
            latest_msg = _latest_ticket_message(session, ticket.id)
            latest_tr = _latest_ticket_triage_run(session, ticket.id)
            latest_job = _latest_ticket_triage_job(session, ticket.id)
            triage_state, _ = _agent_card_triage_state(latest_msg, latest_tr, latest_job)
            triage_state_counts[triage_state] += 1

            final_dept = ensure_dept(ticket.assigned_dept_id)
            if final_dept is not None:
                final_dept["final_count"] = int(final_dept["final_count"]) + 1

            if not latest_tr:
                continue

            latest_runs.append(latest_tr)
            confidence = float(latest_tr.confidence) if latest_tr.confidence is not None else None
            if confidence is not None:
                confidence_values.append(confidence)
            if confidence is None or confidence < svc.retrieval_cfg.needs_review_conf_threshold:
                needs_review_count += 1

            predicted_dept = ensure_dept(latest_tr.dept_pred_id)
            if predicted_dept is not None:
                predicted_dept["predicted_count"] = int(predicted_dept["predicted_count"]) + 1
                if confidence is not None:
                    predicted_dept["confidence_values"].append(confidence)  # type: ignore[union-attr]

            if ticket.assigned_dept_id and latest_tr.dept_pred_id:
                current_route_comparison_total += 1
                if ticket.assigned_dept_id == latest_tr.dept_pred_id:
                    current_route_match_count += 1

        triage_run_stmt = select(TriageRun)
        if since:
            triage_run_stmt = triage_run_stmt.where(TriageRun.triaged_at >= since)
        triage_runs_total = len(session.execute(triage_run_stmt).scalars().all())

        job_stmt = select(TriageJob)
        if since:
            job_stmt = job_stmt.where(TriageJob.requested_at >= since)
        triage_jobs_by_status = Counter(row.status for row in session.execute(job_stmt).scalars().all())

        feedback_stmt = select(RoutingFeedback, TriageRun).join(TriageRun, RoutingFeedback.triage_run_id == TriageRun.id)
        if since:
            feedback_stmt = feedback_stmt.where(RoutingFeedback.created_at >= since)
        feedback_rows = session.execute(feedback_stmt).all()

        manual_feedback_total = len(feedback_rows)
        feedback_comparison_total = 0
        rerouted_routes = 0
        accepted_routes = 0
        quality_values: list[float] = []

        for feedback, triage_run in feedback_rows:
            predicted_id = triage_run.dept_pred_id
            final_id = feedback.dept_final_id
            has_comparison = bool(predicted_id and final_id)
            if has_comparison:
                feedback_comparison_total += 1
                if predicted_id == final_id:
                    accepted_routes += 1
                else:
                    rerouted_routes += 1
            if feedback.quality_score is not None:
                quality_values.append(float(feedback.quality_score))

            final_dept = ensure_dept(feedback.dept_final_id)
            if final_dept is not None:
                final_dept["feedback_total"] = int(final_dept["feedback_total"]) + 1
                if has_comparison:
                    if predicted_id == final_id:
                        final_dept["accepted_count"] = int(final_dept["accepted_count"]) + 1
                    else:
                        final_dept["rerouted_count"] = int(final_dept["rerouted_count"]) + 1
                if feedback.quality_score is not None:
                    final_dept["quality_values"].append(float(feedback.quality_score))  # type: ignore[union-attr]

            predicted_dept = ensure_dept(triage_run.dept_pred_id)
            if predicted_dept is not None and triage_run.confidence is not None:
                predicted_dept["confidence_values"].append(float(triage_run.confidence))  # type: ignore[union-attr]

        email_stmt = select(EmailDelivery)
        if since:
            email_stmt = email_stmt.where(EmailDelivery.created_at >= since)
        email_deliveries_by_status = Counter(row.status for row in session.execute(email_stmt).scalars().all())

        department_items: list[ModerationDepartmentStatsOut] = []
        for raw in dept_stats.values():
            feedback_total = int(raw["feedback_total"])
            accepted_count = int(raw["accepted_count"])
            rerouted_count = int(raw["rerouted_count"])
            comparison_total = accepted_count + rerouted_count
            confidence_raw = raw["confidence_values"]
            quality_raw = raw["quality_values"]
            department_items.append(
                ModerationDepartmentStatsOut(
                    dept_id=str(raw["dept_id"]),
                    name=raw["name"] if raw["name"] is None else str(raw["name"]),
                    predicted_count=int(raw["predicted_count"]),
                    final_count=int(raw["final_count"]),
                    feedback_total=feedback_total,
                    accepted_count=accepted_count,
                    rerouted_count=rerouted_count,
                    accuracy=_round_ratio(accepted_count, comparison_total) if comparison_total else None,
                    avg_confidence=_avg([float(value) for value in confidence_raw]),  # type: ignore[arg-type]
                    avg_quality_score=_avg([float(value) for value in quality_raw]),  # type: ignore[arg-type]
                )
            )

        department_items.sort(
            key=lambda item: (item.feedback_total + item.final_count + item.predicted_count, item.dept_id),
            reverse=True,
        )

        total_tickets = len(tickets)
        tickets_with_triage = len(latest_runs)
        return ModerationStatsOut(
            generated_at=generated_at,
            window_days=days,
            since=since,
            total_tickets=total_tickets,
            active_tickets=active_tickets,
            closed_tickets=closed_tickets,
            tickets_by_status=dict(tickets_by_status),
            triage_runs_total=triage_runs_total,
            tickets_with_triage=tickets_with_triage,
            triage_coverage=_round_ratio(tickets_with_triage, total_tickets),
            triage_state_counts=dict(triage_state_counts),
            triage_jobs_by_status=dict(triage_jobs_by_status),
            needs_review_count=needs_review_count,
            needs_review_rate=_round_ratio(needs_review_count, tickets_with_triage),
            avg_confidence=_avg(confidence_values),
            current_route_comparison_total=current_route_comparison_total,
            current_route_match_count=current_route_match_count,
            current_route_match_rate=(
                _round_ratio(current_route_match_count, current_route_comparison_total)
                if current_route_comparison_total
                else None
            ),
            manual_feedback_total=manual_feedback_total,
            feedback_comparison_total=feedback_comparison_total,
            accepted_routes=accepted_routes,
            rerouted_routes=rerouted_routes,
            feedback_accuracy=(
                _round_ratio(accepted_routes, feedback_comparison_total)
                if feedback_comparison_total
                else None
            ),
            avg_quality_score=_avg(quality_values),
            email_deliveries_by_status=dict(email_deliveries_by_status),
            departments=department_items,
        )
    finally:
        session.close()


@app.get("/tickets/{ticket_id}/messages", response_model=TicketMessagesOut)
def get_ticket_messages_endpoint(ticket_id: str, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
        items = [_message_to_out(m) for m in list_ticket_messages(session, ticket_uuid, ascending=True)]
        return TicketMessagesOut(ticket_id=ticket_id, items=items)
    finally:
        session.close()


@app.post("/tickets/{ticket_id}/messages", response_model=IngestAcceptedOut)
def post_ticket_message(ticket_id: str, payload: TicketMessageCreateIn,
                        current: Operator = Depends(get_current_operator)):
    if payload.author_type not in {"operator", "system", "agent"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Only operator/system messages are supported here")

    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        message = add_operator_message(
            session,
            ticket_uuid,
            current.id if payload.author_type != "system" else None,
            payload.content,
            author_type=payload.author_type,
            external_message_id=payload.external_message_id,
            external_thread_id=payload.external_thread_id,
            metadata=payload.metadata,
        )
        if payload.author_type in {"operator", "agent"} and ticket.status == "new":
            ticket.status = "in_progress"
        trigger_type = "operator_message" if payload.author_type in {"operator", "agent"} else "status_change"
        job = create_triage_job(
            session,
            ticket_id=ticket_uuid,
            message_id=message.id,
            trigger_type=trigger_type,
            priority=90,
        )
        if payload.author_type in {"operator", "agent"}:
            enqueue_user_event_for_ticket(
                session,
                ticket_uuid,
                event_type="operator_message_created",
                payload={
                    "ticket_id": ticket_id,
                    "status": ticket.status,
                    "text": f"Сообщение по обращению <code>{ticket_id}</code>:\n\n{payload.content}",
                },
            )
        session.commit()
        return IngestAcceptedOut(
            ticket_id=ticket_id,
            message_id=str(message.id),
            triage_job_id=str(job.id),
            status=ticket.status,
            triage_status="pending",
        )
    finally:
        session.close()


@app.patch("/tickets/{ticket_id}/status", response_model=StatusOut)
def patch_ticket_status(ticket_id: str, payload: TicketStatusUpdateIn,
                        current: Operator = Depends(get_current_operator)):
    allowed = {"new", "in_progress", "waiting_customer", "waiting_department", "resolved", "closed"}
    if payload.status not in allowed:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported status: {payload.status}")

    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = update_ticket_status(session, ticket_uuid, payload.status)
        status_message = None
        if payload.comment:
            status_message = add_operator_message(session, ticket_uuid, current.id, payload.comment,
                                                  author_type="system")
        if payload.status in {"waiting_department", "resolved", "closed"}:
            status_dedupe = f"ticket_status_changed:{status_message.id}" if status_message else f"ticket_status_changed:{ticket_id}:{payload.status}:{payload.comment or ''}"
            enqueue_user_event_for_ticket(
                session,
                ticket_uuid,
                event_type="ticket_status_changed",
                payload={
                    "ticket_id": ticket_id,
                    "status": payload.status,
                    "text": payload.comment or f"Статус обращения <code>{ticket_id}</code> изменён: {payload.status}",
                },
                dedupe_key=status_dedupe,
            )
        session.commit()
        return StatusOut(ticket_id=ticket_id, status=ticket.status)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    finally:
        session.close()


@app.patch("/tickets/{ticket_id}/assign", response_model=TicketAssignOut)
def patch_ticket_assign(ticket_id: str, payload: TicketAssignIn, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        latest_tr = get_latest_triage_run(session, ticket_uuid)
        prev_dept = ticket.assigned_dept_id
        assignment = save_ticket_assignment(session, ticket_uuid, payload.dept_id, current.id, current.id,
                                            reason=payload.reason)
        ticket.assigned_dept_id = payload.dept_id
        ticket.status = "in_progress"

        lock_ticket_routing_by_operator(
            session,
            ticket_uuid,
            operator_id=current.id,
            dept_id=payload.dept_id,
            reason=payload.reason or "Manual routing update from moderator",
        )

        triage_run_id = None
        was_rerouted = False
        if latest_tr:
            triage_run_id = str(latest_tr.id)
            predicted = latest_tr.dept_pred_id
            was_rerouted = bool(predicted and predicted != payload.dept_id)
            save_routing_feedback(
                session,
                ticket_uuid,
                latest_tr.id,
                current.id,
                payload.dept_id,
                was_rerouted=was_rerouted,
                comment=payload.reason,
                quality_score=payload.quality_score,
            )
        if payload.reason:
            add_operator_message(
                session,
                ticket_uuid,
                current.id,
                f"Маршрут обновлен: {prev_dept or '-'} -> {payload.dept_id}. {payload.reason}",
                author_type="system",
            )
        enqueue_user_event_for_ticket(
            session,
            ticket_uuid,
            event_type="ticket_routed",
            payload={
                "ticket_id": ticket_id,
                "status": ticket.status,
                "dept_id": payload.dept_id,
                "text": f"Ваше обращение <code>{ticket_id}</code> передано в направление {payload.dept_id}.",
            },
            dedupe_key=f"ticket_routed:{assignment.id}",
        )
        session.commit()
        return TicketAssignOut(
            ticket_id=ticket_id,
            assigned_dept_id=ticket.assigned_dept_id,
            assigned_operator_id=str(ticket.assigned_operator_id) if ticket.assigned_operator_id else None,
            triage_run_id=triage_run_id,
            was_rerouted=was_rerouted,
            status=ticket.status,
        )
    finally:
        session.close()


@app.post("/tickets/{ticket_id}/escalate-stub", response_model=TicketEscalateOut, include_in_schema=False)
def escalate_ticket_stub(ticket_id: str, payload: TicketEscalateIn, current: Operator = Depends(get_current_operator)):
    raise HTTPException(status_code=status.HTTP_410_GONE, detail="Use /tickets/{ticket_id}/escalate")
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        latest_tr = get_latest_triage_run(session, ticket_uuid)
        dept_id = _resolve_escalation_department_stub(payload, ticket, latest_tr)
        department = session.get(Department, dept_id) if dept_id else None
        history = []
        if payload.include_history:
            history = [
                {"author_type": m.author_type, "content": m.content, "created_at": m.created_at.isoformat()}
                for m in list_ticket_messages(session, ticket_uuid, ascending=True)
            ]
        if payload.mark_waiting_department:
            ticket.status = "waiting_department"
        ticket.assigned_dept_id = dept_id
        ticket.assigned_operator_id = current.id
        ticket.last_activity_at = utcnow()
        enqueue_user_event_for_ticket(
            session,
            ticket_uuid,
            event_type="ticket_escalated",
            payload={
                "ticket_id": ticket_id,
                "status": ticket.status,
                "dept_id": dept_id,
                "text": f"Обращение <code>{ticket_id}</code> передано в профильный отдел.",
            },
            dedupe_key=f"ticket_escalated:{ticket_id}:{dept_id}:{ticket.status}",
        )
        session.commit()
        preview = {
            "subject": f"[{dept_id or '-'}][{ticket.id}] Escalated ticket",
            "summary": latest_tr.summary if latest_tr else None,
            "history": history,
            "body_prefix": payload.body_prefix,
        }
        return TicketEscalateOut(
            ticket_id=str(ticket.id),
            status=ticket.status,
            assigned_dept_id=dept_id,
            delivery_mode="stub",
            payload_preview=preview,
        )
    finally:
        session.close()


@app.post("/tickets/{ticket_id}/escalate", response_model=TicketEscalateOut)
def escalate_ticket(ticket_id: str, payload: TicketEscalateIn, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        latest_tr = get_latest_triage_run(session, ticket_uuid)
        dept_id = _resolve_escalation_department_stub(payload, ticket, latest_tr)
        department = session.get(Department, dept_id) if dept_id else None
        history = []
        if payload.include_history:
            history = [
                {"author_type": m.author_type, "content": m.content, "created_at": m.created_at.isoformat()}
                for m in list_ticket_messages(session, ticket_uuid, ascending=True)
            ]

        if not dept_id:
            delivery = create_email_delivery(
                session,
                ticket_id=ticket_uuid,
                dept_id=None,
                operator_id=current.id,
                delivery_mode=email_gateway.cfg.delivery_mode,
                provider="smtp",
                status="skipped",
                to_email=None,
                from_email=email_gateway.cfg.smtp_from_email,
                subject=None,
                body=None,
                payload={"reason": "routing_decision_stub"},
                error="Escalation department decision is not connected to the pipeline yet",
            )
            session.commit()
            return TicketEscalateOut(
                ticket_id=str(ticket.id),
                status=ticket.status,
                assigned_dept_id=ticket.assigned_dept_id,
                delivery_mode=email_gateway.cfg.delivery_mode,
                delivery_status=delivery.status,
                delivery_id=str(delivery.id),
                delivery_to=None,
                delivery_error=delivery.last_error,
                payload_preview={"subject": None, "summary": latest_tr.summary if latest_tr else None},
            )

        if not department:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Department not found: {dept_id}")

        prepared = email_gateway.prepare_escalation_email(
            ticket_id=str(ticket.id),
            dept_id=dept_id,
            department_email=department.escalation_email,
            status=ticket.status,
            summary=latest_tr.summary if latest_tr else None,
            history=history,
            draft_reply=latest_tr.draft_reply if latest_tr else None,
            body_prefix=payload.body_prefix,
        )

        if not prepared:
            delivery = create_email_delivery(
                session,
                ticket_id=ticket_uuid,
                dept_id=dept_id,
                operator_id=current.id,
                delivery_mode=email_gateway.cfg.delivery_mode,
                provider="smtp",
                status="skipped",
                to_email=None,
                from_email=email_gateway.cfg.smtp_from_email,
                subject=None,
                body=None,
                payload={"reason": "routing_decision_stub" if not dept_id else "recipient_not_configured"},
                error=(
                    "Escalation department decision is not connected to the pipeline yet"
                    if not dept_id
                    else f"Email recipient is not configured for department {dept_id}"
                ),
            )
            session.commit()
            return TicketEscalateOut(
                ticket_id=str(ticket.id),
                status=ticket.status,
                assigned_dept_id=ticket.assigned_dept_id,
                delivery_mode=email_gateway.cfg.delivery_mode,
                delivery_status=delivery.status,
                delivery_id=str(delivery.id),
                delivery_to=None,
                delivery_error=delivery.last_error,
                payload_preview={"subject": None, "summary": latest_tr.summary if latest_tr else None},
            )

        delivery = create_email_delivery(
            session,
            ticket_id=ticket_uuid,
            dept_id=dept_id,
            operator_id=current.id,
            delivery_mode=email_gateway.cfg.delivery_mode,
            provider=prepared.provider,
            status="pending",
            to_email=prepared.to_email,
            from_email=prepared.from_email,
            subject=prepared.subject,
            body=prepared.body,
            payload={"include_history": payload.include_history},
        )
        delivery_id = delivery.id
        session.commit()
    finally:
        session.close()

    send_result = email_gateway.send(prepared)

    session = get_session()
    try:
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        if send_result.ok:
            delivery = mark_email_delivery_sent(
                session,
                delivery_id,
                provider_message_id=send_result.provider_message_id,
            )
            if payload.mark_waiting_department:
                ticket.status = "waiting_department"
            ticket.assigned_dept_id = dept_id
            ticket.assigned_operator_id = current.id
            ticket.last_activity_at = utcnow()
            enqueue_user_event_for_ticket(
                session,
                ticket_uuid,
                event_type="ticket_escalated",
                payload={
                    "ticket_id": ticket_id,
                    "status": ticket.status,
                    "dept_id": dept_id,
                    "text": f"Обращение <code>{ticket_id}</code> передано в профильный отдел.",
                },
                dedupe_key=f"ticket_escalated:{ticket_id}:{dept_id}:{ticket.status}",
            )
        else:
            delivery = mark_email_delivery_failed(
                session,
                delivery_id,
                status=send_result.status,
                error=send_result.error,
            )

        session.commit()
        preview = {
            "subject": prepared.subject,
            "summary": latest_tr.summary if latest_tr else None,
            "history": history,
            "body_prefix": payload.body_prefix,
        }
        return TicketEscalateOut(
            ticket_id=str(ticket.id),
            status=ticket.status,
            assigned_dept_id=ticket.assigned_dept_id,
            delivery_mode=email_gateway.cfg.delivery_mode,
            delivery_status=delivery.status if delivery else send_result.status,
            delivery_id=str(delivery.id) if delivery else str(delivery_id),
            delivery_to=prepared.to_email,
            delivery_error=delivery.last_error if delivery else send_result.error,
            provider_message_id=delivery.provider_message_id if delivery else send_result.provider_message_id,
            payload_preview=preview,
        )
    finally:
        session.close()


@app.get("/tickets/{ticket_id}/email-deliveries", response_model=EmailDeliveriesOut)
def get_ticket_email_deliveries(ticket_id: str, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
        rows = session.execute(
            select(EmailDelivery)
            .where(EmailDelivery.ticket_id == ticket_uuid)
            .order_by(EmailDelivery.created_at.desc())
        ).scalars().all()
        return EmailDeliveriesOut(items=[_email_delivery_to_out(row) for row in rows])
    finally:
        session.close()


@app.get("/tickets/{ticket_id}/agent-card", response_model=AgentCardOut)
def get_agent_card(ticket_id: str, current: Operator = Depends(get_current_operator)):
    session = get_session()
    try:
        ticket_uuid = _parse_uuid(ticket_id, "ticket_id")
        ticket = get_ticket(session, ticket_uuid)
        if not ticket:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        latest_msg = session.execute(
            select(TicketMessage).where(TicketMessage.ticket_id == ticket_uuid).order_by(
                TicketMessage.created_at.desc())
        ).scalars().first()
        latest_tr = session.execute(
            select(TriageRun).where(TriageRun.ticket_id == ticket_uuid).order_by(TriageRun.triaged_at.desc())
        ).scalars().first()
        latest_job = session.execute(
            select(TriageJob)
            .where(TriageJob.ticket_id == ticket_uuid)
            .order_by(TriageJob.requested_at.desc())
        ).scalars().first()
        triage_state, is_stale = _agent_card_triage_state(latest_msg, latest_tr, latest_job)

        common = {
            "latest_message_id": str(latest_msg.id) if latest_msg else None,
            "triage_message_id": str(latest_tr.message_id) if latest_tr and latest_tr.message_id else None,
            "triaged_at": latest_tr.triaged_at if latest_tr else None,
            "triage_state": triage_state,
            "is_stale": is_stale,
            "latest_triage_job_id": str(latest_job.id) if latest_job else None,
            "latest_triage_job_status": latest_job.status if latest_job else None,
            "latest_triage_job_error": latest_job.last_error if latest_job else None,
            "latest_triage_job_requested_at": latest_job.requested_at if latest_job else None,
            "latest_triage_job_started_at": latest_job.started_at if latest_job else None,
            "latest_triage_job_finished_at": latest_job.finished_at if latest_job else None,
        }
        if not latest_tr:
            return AgentCardOut(ticket_id=ticket_id, triage_run_id=None, agent_card={}, **common)
        agent_card = {
            "language": latest_tr.language or "ru",
            "routing": {
                "top3": latest_tr.dept_top3 or [],
                "confidence": float(latest_tr.confidence or 0.0),
                "needs_review": float(latest_tr.confidence or 0.0) < svc.retrieval_cfg.needs_review_conf_threshold,
            },
            "summary": latest_tr.summary or "",
            "questions": latest_tr.questions or [],
            "draft_reply": latest_tr.draft_reply or "",
            "kb_refs": latest_tr.kb_refs or [],
        }
        return AgentCardOut(ticket_id=ticket_id, triage_run_id=str(latest_tr.id), agent_card=agent_card, **common)
    finally:
        session.close()
