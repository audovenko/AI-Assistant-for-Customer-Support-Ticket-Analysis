from __future__ import annotations

from typing import Any

import gradio as gr

from moderator_client.api_client import BackendError, make_client, require_token
from moderator_client.config import TICKET_STATUSES, email_delivery_status_label, ticket_status_label, ticket_status_value
from moderator_client.departments import (
    department_choices_from_rows,
    department_display_map_from_rows,
    load_department_choices_from_file,
    load_department_display_map_from_file,
    normalize_dept_id,
)
from moderator_client.rendering import (
    parse_quality_score,
    queue_table,
    render_agent_card,
    render_dashboard,
    render_email_deliveries,
    render_messages,
    safe_text,
)


def fetch_tickets(
    token: str,
    base_url: str,
    statuses: list[str] | None,
    dept_filter: str | None,
    only_new: bool,
    only_needs_review: bool,
    search: str | None,
    limit: int | float,
) -> list[dict[str, Any]]:
    active_statuses = ["new"] if only_new else [ticket_status_value(s) for s in (statuses or []) if s]
    params: dict[str, Any] = {"limit": int(limit or 50)}
    if active_statuses:
        params["statuses"] = ",".join(active_statuses)

    dept_id = normalize_dept_id(dept_filter)
    if dept_id:
        params["assigned_dept_id"] = dept_id

    rows = make_client(base_url, token).tickets(params)

    if only_needs_review:
        rows = [row for row in rows if bool(row.get("needs_review"))]

    needle = (search or "").strip().lower()
    if needle:
        rows = [
            row
            for row in rows
            if needle in str(row.get("id") or "").lower()
            or needle in str(row.get("summary") or "").lower()
            or needle in str(row.get("latest_message_preview") or "").lower()
            or needle in str(row.get("assigned_dept_id") or "").lower()
        ]
    return rows


def load_department_display_map(token: str, base_url: str) -> dict[str, str]:
    try:
        rows = make_client(base_url, token).departments(active_only=False)
        return department_display_map_from_rows(rows)
    except BackendError:
        return load_department_display_map_from_file()


def refresh_queue_action(
    token: str | None,
    base_url: str,
    statuses: list[str] | None,
    dept_filter: str,
    only_new: bool,
    only_needs_review: bool,
    search: str,
    limit: int | float,
    selected_ticket_id: str | None,
) -> tuple[list[list[str]], Any, list[dict[str, Any]], str]:
    try:
        active_token = require_token(token)
        rows = fetch_tickets(
            active_token,
            base_url,
            statuses,
            dept_filter,
            only_new,
            only_needs_review,
            search,
            limit,
        )
        dept_map = load_department_display_map(active_token, base_url)
    except BackendError as exc:
        return [], gr.update(choices=[], value=None), [], f"Ошибка очереди: {exc}"

    choices = [str(item.get("id")) for item in rows if item.get("id")]
    current = selected_ticket_id if selected_ticket_id in choices else None
    return queue_table(rows, dept_map), gr.update(choices=choices, value=current), rows, f"Загружено тикетов: {len(rows)}"


def refresh_dashboard_action(
    token: str | None,
    base_url: str,
    days: int | float,
) -> tuple[str, str, list[list[str]], list[list[str]], list[list[str]], list[list[str]], list[list[str]], str]:
    try:
        active_token = require_token(token)
        stats = make_client(base_url, active_token).moderation_stats(int(days or 0))
    except BackendError as exc:
        return (
            f"## Дашборд качества\nОшибка загрузки статистики: {safe_text(exc)}",
            "",
            [],
            [],
            [],
            [],
            [],
            f"Ошибка статистики: {exc}",
        )

    summary, charts, departments, statuses, triage_states, triage_jobs, email_deliveries = render_dashboard(stats)
    total_tickets = int(stats.get("total_tickets") or 0)
    return (
        summary,
        charts,
        departments,
        statuses,
        triage_states,
        triage_jobs,
        email_deliveries,
        f"Статистика обновлена. Тикетов в периоде: {total_tickets}",
    )


def login_action(
    base_url: str,
    email: str,
    password: str,
    statuses: list[str] | None,
    dept_filter: str,
    only_new: bool,
    only_needs_review: bool,
    search: str,
    limit: int | float,
    selected_ticket_id: str | None,
) -> tuple[str, dict[str, Any], str, list[list[str]], Any, list[dict[str, Any]], str, Any, Any, Any]:
    if not email.strip() or not password:
        return (
            "",
            {},
            "Укажите email и пароль оператора.",
            [],
            gr.update(choices=[], value=None),
            [],
            "",
            gr.update(),
            gr.update(visible=True),
            gr.update(visible=False),
        )

    try:
        login_client = make_client(base_url)
        token = login_client.login(email, password)
        client = make_client(base_url, token)
        me = client.me()
        table, ticket_update, rows, queue_status = refresh_queue_action(
            token,
            base_url,
            statuses,
            dept_filter,
            only_new,
            only_needs_review,
            search,
            limit,
            selected_ticket_id,
        )
    except (BackendError, KeyError) as exc:
        return (
            "",
            {},
            f"Ошибка входа: {exc}",
            [],
            gr.update(choices=[], value=None),
            [],
            "",
            gr.update(),
            gr.update(visible=True),
            gr.update(visible=False),
        )

    dept_warning = ""
    try:
        dept_choices = department_choices_from_rows(client.departments(active_only=True))
    except BackendError as exc:
        dept_choices = load_department_choices_from_file()
        dept_warning = f" Справочник департаментов не загружен из backend: {exc}"
        if dept_choices:
            dept_warning += " Используется локальный fallback."

    label = me.get("display_name") or me.get("email") or me.get("id")
    return (
        token,
        me,
        f"Вход выполнен: {label}.{dept_warning}",
        table,
        ticket_update,
        rows,
        queue_status,
        gr.update(choices=dept_choices, value=None),
        gr.update(visible=False),
        gr.update(visible=True),
    )


def load_ticket_action(
    ticket_id: str | None,
    token: str | None,
    base_url: str,
) -> tuple[str, str, str, str, str, str, str, str, str, str]:
    ticket_id = (ticket_id or "").strip()
    if not ticket_id:
        empty_card = "### Карточка обращения\nВыберите тикет из очереди."
        return (
            empty_card,
            "### Подсказка маршрута",
            "### Вопросы",
            "",
            "### Материалы базы знаний",
            "### История сообщений",
            "### Email-доставки",
            "",
            "",
            "",
        )

    try:
        client = make_client(base_url, require_token(token))
        dept_map = load_department_display_map(require_token(token), base_url)
        card_md, top3, questions_md, draft_reply, kb_refs = render_agent_card(
            client.agent_card(ticket_id),
            dept_map,
        )
        messages_md = render_messages(client.messages(ticket_id))
        deliveries = render_email_deliveries(client.email_deliveries(ticket_id), dept_map)
    except BackendError as exc:
        return (
            f"### Карточка обращения\nОшибка загрузки: {safe_text(exc)}",
            "### Подсказка маршрута",
            "### Вопросы",
            "",
            "### Материалы базы знаний",
            "### История сообщений",
            "### Email-доставки",
            f"Ошибка: {exc}",
            ticket_id,
            "",
        )
    return card_md, top3, questions_md, draft_reply, kb_refs, messages_md, deliveries, "", ticket_id, ""


def dept_choice_to_text(choice: str | None) -> str:
    return normalize_dept_id(choice)


def select_ticket_from_queue(rows: list[dict[str, Any]], evt: gr.SelectData) -> Any:
    try:
        row_index = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        row = rows[int(row_index)]
        ticket_id = str(row.get("id") or "")
    except Exception:
        return gr.update()
    return gr.update(value=ticket_id)


def assign_action(
    ticket_id: str | None,
    dept_id: str,
    dept_choice: str | None,
    reason: str,
    quality_score: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str]:
    ticket_id = (ticket_id or "").strip()
    dept_id = normalize_dept_id(dept_id) or normalize_dept_id(dept_choice)
    if not ticket_id:
        return "Выберите тикет.", gr.update()
    if not dept_id:
        return "Введите финальный dept_id для ручного маршрута.", gr.update()

    try:
        client = make_client(base_url, require_token(token))
        payload: dict[str, Any] = {"dept_id": dept_id, "reason": reason.strip() or None}
        score = parse_quality_score(quality_score)
        if score is not None:
            payload["quality_score"] = score
        result = client.assign(ticket_id, payload)
        messages_md = render_messages(client.messages(ticket_id))
    except BackendError as exc:
        return f"Ошибка assign: {exc}", gr.update()

    rerouted = "да" if result.get("was_rerouted") else "нет"
    return (
        f"Маршрут зафиксирован: {result.get('assigned_dept_id')} · статус {ticket_status_label(result.get('status'))} · rerouted: {rerouted}",
        messages_md,
    )


def post_operator_message(
    ticket_id: str | None,
    content: str,
    action: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str, str]:
    ticket_id = (ticket_id or "").strip()
    content = (content or "").strip()
    if not ticket_id:
        return "Выберите тикет.", gr.update(), content
    if not content:
        return "Введите текст сообщения.", gr.update(), content

    try:
        client = make_client(base_url, require_token(token))
        payload = {
            "author_type": "operator",
            "content": content,
            "metadata": {"moderator_action": action, "client": "gradio"},
        }
        result = client.post_message(ticket_id, payload)
        messages_md = render_messages(client.messages(ticket_id))
    except BackendError as exc:
        return f"Ошибка отправки сообщения: {exc}", gr.update(), content

    return f"Сообщение сохранено. Triage job: {result.get('triage_job_id')}", messages_md, ""


def send_question_action(
    ticket_id: str | None,
    content: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str, str]:
    ticket_id = (ticket_id or "").strip()
    content = (content or "").strip()
    if not ticket_id:
        return "Выберите тикет.", gr.update(), content
    if not content:
        return "Введите текст уточняющего вопроса.", gr.update(), content

    try:
        client = make_client(base_url, require_token(token))
        payload = {
            "author_type": "operator",
            "content": content,
            "metadata": {"moderator_action": "clarifying_question", "client": "gradio"},
        }
        result = client.post_message(ticket_id, payload)
        status_result = client.change_status(
            ticket_id,
            {"status": "waiting_customer", "comment": "Запрошены уточнения у клиента"},
        )
        messages_md = render_messages(client.messages(ticket_id))
    except BackendError as exc:
        return f"Ошибка отправки уточнения: {exc}", gr.update(), content

    return (
        f"Уточнение отправлено. Статус: {ticket_status_label(status_result.get('status'))}. Triage job: {result.get('triage_job_id')}",
        messages_md,
        "",
    )


def send_reply_action(
    ticket_id: str | None,
    content: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str, str]:
    ticket_id = (ticket_id or "").strip()
    content = (content or "").strip()
    if not ticket_id:
        return "Выберите тикет.", gr.update(), content
    if not content:
        return "Введите текст ответа клиенту.", gr.update(), content

    try:
        client = make_client(base_url, require_token(token))
        payload = {
            "author_type": "operator",
            "content": content,
            "metadata": {"moderator_action": "reply_to_customer", "client": "gradio"},
        }
        result = client.post_message(ticket_id, payload)
        status_result = client.change_status(
            ticket_id,
            {"status": "in_progress", "comment": "Оператор подготовил ответ"},
        )
        messages_md = render_messages(client.messages(ticket_id))
    except BackendError as exc:
        return f"Ошибка отправки ответа: {exc}", gr.update(), content

    return (
        f"Ответ отправлен. Статус: {ticket_status_label(status_result.get('status'))}. Triage job: {result.get('triage_job_id')}",
        messages_md,
        "",
    )


def copy_draft_to_reply(draft_reply: str) -> str:
    return draft_reply or ""


def change_status_action(
    ticket_id: str | None,
    new_status: str,
    comment: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str]:
    ticket_id = (ticket_id or "").strip()
    if not ticket_id:
        return "Выберите тикет.", gr.update()
    new_status = ticket_status_value(new_status)
    if new_status not in TICKET_STATUSES:
        return "Выберите корректный статус.", gr.update()

    try:
        client = make_client(base_url, require_token(token))
        result = client.change_status(ticket_id, {"status": new_status, "comment": comment.strip() or None})
        messages_md = render_messages(client.messages(ticket_id))
    except BackendError as exc:
        return f"Ошибка статуса: {exc}", gr.update()

    return f"Статус обновлён: {ticket_status_label(result.get('status'))}", messages_md


def close_ticket_action(
    ticket_id: str | None,
    comment: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str]:
    return change_status_action(
        ticket_id,
        "closed",
        comment.strip() or "Тикет закрыт из Gradio UI",
        token,
        base_url,
    )


def escalate_action(
    ticket_id: str | None,
    dept_id: str,
    dept_choice: str | None,
    include_history: bool,
    mark_waiting_department: bool,
    body_prefix: str,
    token: str | None,
    base_url: str,
) -> tuple[str, str]:
    ticket_id = (ticket_id or "").strip()
    dept_id = normalize_dept_id(dept_id) or normalize_dept_id(dept_choice)
    if not ticket_id:
        return "Выберите тикет.", gr.update()
    if not dept_id:
        return "Для email-эскалации нужно явно ввести dept_id. Triage top3 здесь не используется автоматически.", gr.update()

    try:
        client = make_client(base_url, require_token(token))
        payload = {
            "dept_id": dept_id,
            "include_history": bool(include_history),
            "body_prefix": body_prefix.strip() or None,
            "mark_waiting_department": bool(mark_waiting_department),
        }
        result = client.escalate(ticket_id, payload)
        dept_map = load_department_display_map(require_token(token), base_url)
        rows = client.email_deliveries(ticket_id)
        deliveries = render_email_deliveries(rows, dept_map)
    except BackendError as exc:
        return f"Ошибка эскалации: {exc}", gr.update()

    status = email_delivery_status_label(result.get("delivery_status") or "unknown")
    to_email = result.get("delivery_to") or "-"
    error = result.get("delivery_error")
    message = f"Эскалация выполнена: {status}. Dept: {dept_id}. Email: {to_email}."
    if error:
        message += f" Ошибка: {error}"
    return message, deliveries


def refresh_deliveries_action(
    ticket_id: str | None,
    token: str | None,
    base_url: str,
) -> tuple[str, str]:
    ticket_id = (ticket_id or "").strip()
    if not ticket_id:
        return "### Email-доставки\nВыберите тикет.", "Выберите тикет."
    try:
        client = make_client(base_url, require_token(token))
        active_token = require_token(token)
        dept_map = load_department_display_map(active_token, base_url)
        rows = client.email_deliveries(ticket_id)
        deliveries = render_email_deliveries(rows, dept_map)
    except BackendError as exc:
        return gr.update(), f"Ошибка истории email: {exc}"
    return deliveries, f"Email-доставки обновлены: {len(rows)}"
