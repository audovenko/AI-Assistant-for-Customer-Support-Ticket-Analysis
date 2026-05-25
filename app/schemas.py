from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    id: str
    email: str | None
    display_name: str
    role: str


class DepartmentOut(BaseModel):
    dept_id: str
    name: str
    short_desc: str | None = None
    escalation_email: str | None = None
    scope_in: str | None = None
    scope_out: str | None = None
    keywords: list[str] = Field(default_factory=list)
    example_requests: list[str] = Field(default_factory=list)
    priority: int | None = None
    is_active: bool
    updated_at: datetime


class DepartmentsOut(BaseModel):
    items: list[DepartmentOut]


class IngestIn(BaseModel):
    channel: str = Field(default="api_test")
    integration_id: str = Field(default="mvp")
    sender_ref: str = Field(..., min_length=1)
    external_message_id: str | None = None
    external_thread_id: str | None = None
    content: str = Field(..., min_length=1)
    force_new_ticket: bool = False


class CustomerTicketMessageIn(BaseModel):
    channel: str = Field(default="api_test")
    integration_id: str = Field(default="mvp")
    sender_ref: str = Field(..., min_length=1)
    external_message_id: str | None = None
    external_thread_id: str | None = None
    content: str = Field(..., min_length=1)


class IngestOut(BaseModel):
    ticket_id: str
    message_id: str
    status: str
    triage_run_id: str
    agent_card: dict[str, Any]


class AgentCardOut(BaseModel):
    ticket_id: str
    latest_message_id: str | None = None
    triage_run_id: str | None = None
    triage_message_id: str | None = None
    triaged_at: datetime | None = None
    triage_state: str = "not_started"
    is_stale: bool = False
    latest_triage_job_id: str | None = None
    latest_triage_job_status: str | None = None
    latest_triage_job_error: str | None = None
    latest_triage_job_requested_at: datetime | None = None
    latest_triage_job_started_at: datetime | None = None
    latest_triage_job_finished_at: datetime | None = None
    agent_card: dict[str, Any]


class TicketOut(BaseModel):
    id: str
    status: str
    channel: str
    integration_id: str
    created_at: datetime
    last_activity_at: datetime
    assigned_dept_id: str | None = None
    assigned_operator_id: str | None = None
    latest_message_id: str | None = None
    latest_message_preview: str | None = None
    triage_run_id: str | None = None
    triage_state: str = "not_started"
    is_stale: bool = False
    summary: str | None = None
    confidence: float | None = None
    needs_review: bool = True


class TicketsOut(BaseModel):
    items: list[TicketOut]


class ModerationDepartmentStatsOut(BaseModel):
    dept_id: str
    name: str | None = None
    predicted_count: int = 0
    final_count: int = 0
    feedback_total: int = 0
    accepted_count: int = 0
    rerouted_count: int = 0
    accuracy: float | None = None
    avg_confidence: float | None = None
    avg_quality_score: float | None = None


class ModerationStatsOut(BaseModel):
    generated_at: datetime
    window_days: int
    since: datetime | None = None
    total_tickets: int
    active_tickets: int
    closed_tickets: int
    tickets_by_status: dict[str, int] = Field(default_factory=dict)
    triage_runs_total: int
    tickets_with_triage: int
    triage_coverage: float
    triage_state_counts: dict[str, int] = Field(default_factory=dict)
    triage_jobs_by_status: dict[str, int] = Field(default_factory=dict)
    needs_review_count: int
    needs_review_rate: float
    avg_confidence: float | None = None
    current_route_comparison_total: int
    current_route_match_count: int
    current_route_match_rate: float | None = None
    manual_feedback_total: int
    feedback_comparison_total: int
    accepted_routes: int
    rerouted_routes: int
    feedback_accuracy: float | None = None
    avg_quality_score: float | None = None
    email_deliveries_by_status: dict[str, int] = Field(default_factory=dict)
    departments: list[ModerationDepartmentStatsOut] = Field(default_factory=list)


class TicketMessageOut(BaseModel):
    id: str
    ticket_id: str
    identity_id: str | None = None
    operator_id: str | None = None
    author_type: str
    content: str
    channel: str
    integration_id: str
    external_message_id: str | None = None
    external_thread_id: str | None = None
    created_at: datetime
    sent_at: datetime | None = None
    received_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TicketMessagesOut(BaseModel):
    ticket_id: str
    items: list[TicketMessageOut]


class TicketMessageCreateIn(BaseModel):
    author_type: str = Field(default="agent")
    content: str = Field(..., min_length=1)
    external_message_id: str | None = None
    external_thread_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TicketStatusUpdateIn(BaseModel):
    status: str
    comment: str | None = None


class StatusOut(BaseModel):
    ticket_id: str
    status: str


class TicketAssignIn(BaseModel):
    dept_id: str
    reason: str | None = None
    quality_score: int | None = Field(default=None, ge=1, le=5)


class TicketAssignOut(BaseModel):
    ticket_id: str
    assigned_dept_id: str | None = None
    assigned_operator_id: str | None = None
    triage_run_id: str | None = None
    was_rerouted: bool = False
    status: str


class TicketEscalateIn(BaseModel):
    dept_id: str | None = None
    include_history: bool = True
    body_prefix: str | None = None
    mark_waiting_department: bool = True


class TicketEscalateOut(BaseModel):
    ticket_id: str
    status: str
    assigned_dept_id: str | None = None
    delivery_mode: str = "smtp"
    delivery_status: str = "skipped"
    delivery_id: str | None = None
    delivery_to: str | None = None
    delivery_error: str | None = None
    provider_message_id: str | None = None
    payload_preview: dict[str, Any] = Field(default_factory=dict)


class EmailDeliveryOut(BaseModel):
    id: str
    ticket_id: str
    dept_id: str | None = None
    requested_by_operator_id: str | None = None
    delivery_mode: str
    provider: str | None = None
    status: str
    to_email: str | None = None
    from_email: str | None = None
    subject: str | None = None
    provider_message_id: str | None = None
    last_error: str | None = None
    created_at: datetime
    sent_at: datetime | None = None


class EmailDeliveriesOut(BaseModel):
    items: list[EmailDeliveryOut]


class TelegramUserLinkIn(BaseModel):
    telegram_user_id: str
    telegram_chat_id: str
    channel: str
    integration_id: str
    sender_ref: str


class TelegramOperatorLinkIn(BaseModel):
    telegram_user_id: str
    telegram_chat_id: str


class TelegramLinkOut(BaseModel):
    registered: bool = True


class OutboxEventOut(BaseModel):
    id: str
    event_type: str
    target_bot: str
    ticket_id: str | None = None
    target_user_id: str | None = None
    target_chat_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class OutboxPollOut(BaseModel):
    items: list[OutboxEventOut]


class OutboxAckIn(BaseModel):
    success: bool = True
    error: str | None = None


class OutboxAckOut(BaseModel):
    id: str
    status: str


class IngestAcceptedOut(BaseModel):
    ticket_id: str
    message_id: str
    triage_job_id: str
    status: str
    triage_status: str = "pending"


class TriageJobOut(BaseModel):
    id: str
    ticket_id: str
    message_id: str
    trigger_type: str
    status: str
    attempt_count: int
    requested_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None


class IndexJobCreateIn(BaseModel):
    job_type: str = Field(default="rebuild_faiss")
    priority: int = Field(default=100, ge=0, le=1000)
    payload: dict[str, Any] = Field(default_factory=dict)


class IndexJobOut(BaseModel):
    id: str
    job_type: str
    status: str
    attempt_count: int
    priority: int
    requested_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None
    worker_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)


class IndexStatusOut(BaseModel):
    latest_job: IndexJobOut | None = None
    index_signature: dict[str, Any] = Field(default_factory=dict)
    loaded_index_signature: dict[str, Any] = Field(default_factory=dict)
    loaded: bool = False
    in_memory_matches_disk: bool = False
    last_reload_at: datetime | None = None
    last_reload_error: str | None = None
    reload_count: int = 0
