from __future__ import annotations

import os
from typing import Any

import gradio as gr

from moderator_client.actions import (
    assign_action,
    change_status_action,
    close_ticket_action,
    copy_draft_to_reply,
    dept_choice_to_text,
    escalate_action,
    load_ticket_action,
    login_action,
    refresh_deliveries_action,
    refresh_dashboard_action,
    refresh_queue_action,
    send_question_action,
    send_reply_action,
)
from moderator_client.api_client import BackendError, make_client
from moderator_client.config import (
    CSS,
    DASHBOARD_DEPARTMENT_HEADERS,
    DASHBOARD_DISTRIBUTION_HEADERS,
    DEFAULT_BACKEND_URL,
    QUEUE_HEADERS,
    TICKET_STATUS_CHOICES,
)
from moderator_client.departments import load_department_choices_from_file

SESSION_STORAGE_KEY = "support_ai_moderator_session"


def create_theme() -> gr.themes.Base:
    return gr.themes.Default(primary_hue="blue", neutral_hue="blue").set(
        body_background_fill="#ffffff",
        body_text_color="#172b4d",
        body_text_color_subdued="#36577f",
        background_fill_primary="#ffffff",
        background_fill_secondary="#ffffff",
        block_background_fill="#ffffff",
        block_border_color="#cfe0ff",
        block_info_text_color="#36577f",
        block_label_background_fill="#ffffff",
        block_label_border_color="#cfe0ff",
        block_label_text_color="#36577f",
        border_color_primary="#cfe0ff",
        border_color_accent="#4c86e8",
        input_background_fill="#ffffff",
        input_border_color="#cfe0ff",
        input_placeholder_color="#5c6f95",
        button_primary_background_fill="#4c86e8",
        button_primary_background_fill_hover="#3f76d4",
        button_primary_text_color="#ffffff",
        button_secondary_background_fill="#ffffff",
        button_secondary_background_fill_hover="#e9f2ff",
        button_secondary_text_color="#172b4d",
        code_background_fill="#f1edff",
        table_text_color="#172b4d",
        table_border_color="#cfe0ff",
        table_odd_background_fill="#ffffff",
        table_even_background_fill="#fbfaff",
        table_row_focus="#f5f2ff",
        table_radius="4px",
    )


def ensure_localhost_bypasses_proxy() -> None:
    localhost_hosts = ["127.0.0.1", "localhost", "::1"]
    for key in ("NO_PROXY", "no_proxy"):
        existing = os.getenv(key, "")
        values = [item.strip() for item in existing.split(",") if item.strip()]
        lowered = {item.lower() for item in values}
        for host in localhost_hosts:
            if host.lower() not in lowered:
                values.append(host)
                lowered.add(host.lower())
        os.environ[key] = ",".join(values)


def empty_ticket_outputs() -> tuple[
    str, str, str, str, str, str, str, str, str, str]:
    return load_ticket_action("", "", DEFAULT_BACKEND_URL)


def empty_dashboard_outputs() -> tuple[str, str, list[list[str]], list[list[str]], list[list[str]], list[list[str]], list[list[str]], str]:
    return "## Дашборд качества\nДанные ещё не загружены.", "", [], [], [], [], [], ""


def load_ticket_preserving_status_action(
        ticket_id: str | None,
        token: str | None,
        base_url: str,
        status_message: str,
) -> tuple[str, str, str, str, str, str, str, str, str, str]:
    outputs = list(load_ticket_action(ticket_id, token, base_url))
    outputs[7] = status_message
    return tuple(outputs)  # type: ignore[return-value]


def session_payload(
        token: str | None,
        base_url: str | None,
        view: str = "queue",
        ticket_id: str | None = None,
) -> dict[str, str]:
    """Payload stored in browser local storage.

    BrowserState is used not only for auth, but also for restoring the last
    visible page after browser refresh. Gradio's gr.State is session-local and
    should not be the only source for navigation state.
    """
    token = (token or "").strip()
    if not token:
        return {}

    normalized_view = (view or "queue").strip().lower()
    if normalized_view not in {"queue", "ticket", "dashboard"}:
        normalized_view = "queue"

    payload = {
        "token": token,
        "base_url": base_url or DEFAULT_BACKEND_URL,
        "view": normalized_view,
    }
    ticket_id = (ticket_id or "").strip()
    if ticket_id:
        payload["ticket_id"] = ticket_id
    return payload


def persist_session_action(
        token: str | None,
        base_url: str | None,
        view: str = "queue",
        ticket_id: str | None = None,
) -> dict[str, str]:
    return session_payload(token, base_url, view, ticket_id)


def clear_session_action() -> dict[str, str]:
    return {}


def normalize_view(view: str | None) -> str:
    view = (view or "login").strip().lower()
    return view if view in {"login", "queue", "ticket", "dashboard"} else "login"


def navigation_style(view: str | None) -> str:
    view = normalize_view(view)
    display = {name: "none" for name in ("login", "queue", "ticket", "dashboard")}
    display[view] = "flex"
    return f"""
<style>
#login-page,
#queue-page,
#ticket-page,
#dashboard-page {{
    display: none !important;
}}

#login-page {{
    display: {display["login"]} !important;
    flex-direction: column !important;
}}

#queue-page {{
    display: {display["queue"]} !important;
    flex-direction: column !important;
}}

#ticket-page {{
    display: {display["ticket"]} !important;
    flex-direction: column !important;
}}

#dashboard-page {{
    display: {display["dashboard"]} !important;
    flex-direction: column !important;
}}
</style>
"""


def view_update(view: str | None):
    return gr.update(value=navigation_style(view))


def _empty_ticket_outputs() -> tuple[
    str, str, str, str, str, str, str, str, str, str
]:
    return empty_ticket_outputs()


def _empty_dashboard_outputs() -> tuple[
    str, str, list[list[str]], list[list[str]], list[list[str]], list[list[str]], list[list[str]], str
]:
    return empty_dashboard_outputs()


def restore_session_action(
        session: dict[str, Any] | None,
        base_url: str,
) -> tuple[Any, ...]:
    """Restore auth and navigation state.

    Heavy content loading is intentionally deferred to a chained event, so the
    target page is visible before queue/ticket components receive their data.
    """
    session = session or {}
    token = str(session.get("token") or "").strip()
    restored_base_url = str(session.get("base_url") or base_url or DEFAULT_BACKEND_URL)
    stored_view = str(session.get("view") or "queue").strip().lower()
    stored_ticket_id = str(session.get("ticket_id") or "").strip()

    if stored_view not in {"queue", "ticket", "dashboard"}:
        stored_view = "queue"

    ticket_outputs = _empty_ticket_outputs()
    dashboard_outputs = _empty_dashboard_outputs()

    if not token:
        page_update = view_update("login")
        return (
            "",
            {},
            restored_base_url,
            "",
            [],
            gr.update(choices=[], value=None),
            [],
            "",
            "login",
            *ticket_outputs,
            *dashboard_outputs,
            {},
            page_update,
        )

    try:
        client = make_client(restored_base_url, token)
        user = client.me()
    except BackendError as exc:
        page_update = view_update("login")
        return (
            "",
            {},
            restored_base_url,
            f"Сессия не восстановлена: {exc}",
            [],
            gr.update(choices=[], value=None),
            [],
            "",
            "login",
            *ticket_outputs,
            *dashboard_outputs,
            {},
            page_update,
        )

    if stored_view == "ticket":
        target_view = "ticket" if stored_ticket_id else "queue"
    else:
        target_view = stored_view
    selected_ticket_value = stored_ticket_id if target_view == "ticket" else None
    selected_ticket_update = gr.update(
        choices=[stored_ticket_id] if stored_ticket_id else [],
        value=selected_ticket_value,
    )
    page_update = view_update(target_view)
    restored_session = session_payload(token, restored_base_url, target_view, stored_ticket_id)
    queue_status = "Сессия восстановлена. Загружаем данные..."

    return (
        token,
        user,
        restored_base_url,
        "",
        [],
        selected_ticket_update,
        [],
        queue_status,
        target_view,
        *ticket_outputs,
        *dashboard_outputs,
        restored_session,
        page_update,
    )


def load_restored_content_action(
        token: str | None,
        base_url: str,
        statuses: list[str] | None,
        dept_filter: str,
        only_new: bool,
        only_needs_review: bool,
        search: str,
        limit: int | float,
        selected_ticket_id: str | None,
        current_view: str,
        dashboard_days: int | float,
        session: dict[str, Any] | None,
) -> tuple[Any, ...]:
    """Load queue and, if needed, the restored ticket after the page is visible."""
    session = session or {}
    view = (current_view or session.get("view") or "queue").strip().lower()
    stored_ticket_id = str(session.get("ticket_id") or selected_ticket_id or "").strip()

    if not (token or "").strip():
        return (
            [],
            gr.update(choices=[], value=None),
            [],
            "",
            *_empty_ticket_outputs(),
            *_empty_dashboard_outputs(),
            {},
        )

    queue_table_rows, selected_update, queue_rows, queue_status = refresh_queue_action(
        token,
        base_url,
        statuses,
        dept_filter,
        only_new,
        only_needs_review,
        search,
        limit,
        stored_ticket_id,
    )

    ticket_choices = [str(item.get("id")) for item in queue_rows if item.get("id")]
    if stored_ticket_id and stored_ticket_id not in ticket_choices:
        ticket_choices.append(stored_ticket_id)

    if view == "ticket" and stored_ticket_id:
        selected_update = gr.update(choices=ticket_choices, value=stored_ticket_id)
        ticket_outputs = load_ticket_action(stored_ticket_id, token, base_url)
        dashboard_outputs = _empty_dashboard_outputs()
        next_session = session_payload(token, base_url, "ticket", stored_ticket_id)
    elif view == "dashboard":
        selected_update = gr.update(choices=ticket_choices, value=None)
        ticket_outputs = _empty_ticket_outputs()
        dashboard_outputs = refresh_dashboard_action(token, base_url, dashboard_days)
        next_session = session_payload(token, base_url, "dashboard", None)
    else:
        selected_update = gr.update(choices=ticket_choices, value=None)
        ticket_outputs = _empty_ticket_outputs()
        dashboard_outputs = _empty_dashboard_outputs()
        next_session = session_payload(token, base_url, "queue", None)

    return (
        queue_table_rows,
        selected_update,
        queue_rows,
        queue_status,
        *ticket_outputs,
        *dashboard_outputs,
        next_session,
    )


def logout_action() -> tuple[Any, ...]:
    page_update = view_update("login")
    return (
        "",
        {},
        "Вы вышли из рабочей области.",
        "login",
        page_update,
    )


def login_to_queue_action(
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
) -> tuple[Any, ...]:
    """Authenticate and switch the UI to the queue page.

    The queue itself is loaded by the next chained event. This avoids updating
    Dataframe/Dropdown components while their parent page is still hidden, which
    can make Gradio render the content only after browser refresh.
    """
    if not (email or "").strip() or not password:
        page_update = view_update("login")
        return (
            "",
            {},
            "Укажите email и пароль оператора.",
            gr.update(),
            "login",
            page_update,
        )

    try:
        login_client = make_client(base_url)
        token = login_client.login(email, password)
        client = make_client(base_url, token)
        me = client.me()
    except (BackendError, KeyError) as exc:
        page_update = view_update("login")
        return (
            "",
            {},
            f"Ошибка входа: {exc}",
            gr.update(),
            "login",
            page_update,
        )

    dept_warning = ""
    try:
        from moderator_client.departments import department_choices_from_rows

        dept_choices = department_choices_from_rows(client.departments(active_only=True))
    except BackendError as exc:
        dept_choices = load_department_choices_from_file()
        dept_warning = f" Справочник департаментов не загружен из backend: {exc}"
        if dept_choices:
            dept_warning += " Используется локальный fallback."

    view = "queue"
    page_update = view_update(view)
    selected_ticket_id = (selected_ticket_id or "").strip() or None
    label = me.get("display_name") or me.get("email") or me.get("id")

    return (
        token,
        me,
        f"Вход выполнен: {label}.{dept_warning} Загружаем очередь...",
        gr.update(choices=dept_choices, value=None),
        view,
        page_update,
    )


def load_queue_after_navigation_action(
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
    """Load queue after the queue page has already become visible."""
    return refresh_queue_action(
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


def back_to_queue_action(
        token: str | None,
        base_url: str,
        selected_ticket_id: str | None,
) -> tuple[Any, ...]:
    view = "queue"
    page_update = view_update(view)
    session = session_payload(token, base_url, view, selected_ticket_id)
    return (
        "",
        view,
        page_update,
    )


def open_dashboard_page_action() -> tuple[str, Any, str]:
    view = "dashboard"
    return "Загружаем статистику...", view, view_update(view)


def open_ticket_page_action(
        ticket_id: str | None,
        token: str | None,
        base_url: str,
) -> tuple[Any, ...]:
    """Switch to ticket page first; data is loaded by the chained event."""
    ticket_id = (ticket_id or "").strip()
    view = "ticket" if ticket_id else "queue"
    page_update = view_update(view)
    session = session_payload(token, base_url, view, ticket_id)
    status = "Загружаем карточку..." if ticket_id else "Выберите тикет."
    return (
        ticket_id,
        status,
        view,
        page_update,
    )


def ticket_id_from_table_row(table: Any, row_index: int) -> str:
    if hasattr(table, "iloc"):
        return str(table.iloc[row_index, 0] or "")
    if isinstance(table, dict):
        rows = table.get("data") or table.get("values") or []
        row = rows[row_index]
    else:
        row = table[row_index]
    if isinstance(row, dict):
        return str(row.get("ticket_id") or row.get("id") or "")
    if isinstance(row, (list, tuple)) and row:
        return str(row[0] or "")
    return ""


def open_ticket_from_queue_action(
        table: Any,
        token: str | None,
        base_url: str,
        evt: gr.SelectData,
) -> tuple[Any, ...]:
    """Select a row and switch to ticket page before loading heavy content."""
    try:
        row_index = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        ticket_id = ticket_id_from_table_row(table, int(row_index))
    except Exception:
        ticket_id = ""

    view = "ticket" if ticket_id else "queue"
    page_update = view_update(view)
    session = session_payload(token, base_url, view, ticket_id)
    status = "Загружаем карточку..." if ticket_id else "Не удалось определить ticket_id."

    return (
        gr.update(value=ticket_id) if ticket_id else gr.update(),
        ticket_id,
        status,
        view,
        page_update,
    )


def create_app() -> gr.Blocks:
    department_choices = load_department_choices_from_file()

    with gr.Blocks(title="Support AI Moderator") as demo:
        backend_url = gr.State(DEFAULT_BACKEND_URL)
        token_state = gr.State("")
        user_state = gr.State({})
        queue_state = gr.State([])
        selected_ticket_state = gr.State("")
        current_view = gr.State("login")
        browser_session = gr.BrowserState({}, storage_key=SESSION_STORAGE_KEY)
        page_router = gr.HTML(navigation_style("login"), elem_id="page-router")

        with gr.Column(visible=True, elem_id="login-page") as login_page:
            with gr.Column(elem_id="login-card"):
                gr.Markdown("## Support AI", elem_id="login-brand")
                gr.Markdown("### Войдите, чтобы продолжить", elem_id="login-heading")
                email = gr.Textbox(
                    label="Логин",
                    value=os.getenv("GRADIO_DEFAULT_EMAIL", ""),
                    placeholder="Введите логин или email",
                    elem_id="login-email",
                )
                password = gr.Textbox(
                    label="Пароль",
                    type="password",
                    value=os.getenv("GRADIO_DEFAULT_PASSWORD", ""),
                    placeholder="Введите пароль",
                    elem_id="login-password",
                )
                login_btn = gr.Button("Авторизоваться", variant="primary", elem_id="login-button")
                login_status = gr.Markdown("", elem_id="login-status")

        with gr.Column(visible=True, elem_id="queue-page") as queue_page:
            with gr.Row(elem_id="workspace-header"):
                gr.Markdown("# Support AI · очередь обращений", elem_id="workspace-title")
                dashboard_btn = gr.Button("Статистика", scale=0)
                logout_btn = gr.Button("Выйти", scale=0, elem_id="logout-button")

            with gr.Row(elem_id="queue-layout"):
                with gr.Column(scale=1, min_width=280, elem_id="filters-panel"):
                    gr.Markdown("## Фильтры")
                    status_filter = gr.Dropdown(
                        choices=TICKET_STATUS_CHOICES,
                        multiselect=True,
                        label="Статусы",
                        value=[],
                    )
                    dept_filter = gr.Textbox(label="Департамент", placeholder="например D02")
                    only_new = gr.Checkbox(label="Только новые", value=False)
                    only_needs_review = gr.Checkbox(label="Только needs_review", value=False)
                    search = gr.Textbox(label="Поиск", placeholder="ticket_id, summary, preview, dept_id")
                    limit = gr.Slider(10, 200, value=50, step=10, label="Лимит")
                    refresh_queue_btn = gr.Button("Обновить очередь", variant="primary")
                    queue_status = gr.Markdown("", elem_id="queue-status")

                with gr.Column(scale=4, min_width=640, elem_id="tickets-panel"):
                    with gr.Row(elem_id="tickets-toolbar"):
                        gr.Markdown("## Тикеты")
                        selected_ticket = gr.Dropdown(
                            label="Открыть ticket_id",
                            choices=[],
                            interactive=True,
                            scale=2,
                        )
                        open_ticket_btn = gr.Button("Открыть тикет", variant="primary", scale=0)
                    queue = gr.Dataframe(
                        headers=QUEUE_HEADERS,
                        value=[],
                        type="array",
                        interactive=False,
                        label="Очередь",
                        max_height=720,
                        elem_id="tickets-table",
                    )

        with gr.Column(visible=True, elem_id="dashboard-page") as dashboard_page:
            with gr.Row(elem_id="dashboard-header"):
                dashboard_back_btn = gr.Button("Назад к очереди", scale=0)
                gr.Markdown("# Support AI · дашборд качества", elem_id="dashboard-title")
                dashboard_refresh_btn = gr.Button("Обновить статистику", variant="primary", scale=0)
                logout_dashboard_btn = gr.Button("Выйти", scale=0)

            dashboard_status = gr.Markdown("", elem_id="dashboard-status")

            with gr.Row(elem_id="dashboard-controls"):
                dashboard_days = gr.Slider(
                    minimum=0,
                    maximum=365,
                    value=30,
                    step=1,
                    label="Период, дней (0 — всё время)",
                )

            with gr.Row(elem_id="dashboard-layout"):
                with gr.Column(scale=2, min_width=360, elem_id="dashboard-summary-panel"):
                    dashboard_summary = gr.Markdown("## Дашборд качества\nДанные ещё не загружены.")
                    status_distribution = gr.Dataframe(
                        headers=DASHBOARD_DISTRIBUTION_HEADERS,
                        value=[],
                        type="array",
                        interactive=False,
                        label="Статусы тикетов",
                        max_height=260,
                        elem_id="dashboard-status-table",
                    )
                    triage_state_distribution = gr.Dataframe(
                        headers=DASHBOARD_DISTRIBUTION_HEADERS,
                        value=[],
                        type="array",
                        interactive=False,
                        label="Состояния анализа",
                        max_height=260,
                        elem_id="dashboard-triage-state-table",
                    )

                with gr.Column(scale=3, min_width=520, elem_id="dashboard-quality-panel"):
                    dashboard_charts = gr.HTML("", elem_id="dashboard-charts")
                    department_stats = gr.Dataframe(
                        headers=DASHBOARD_DEPARTMENT_HEADERS,
                        value=[],
                        type="array",
                        interactive=False,
                        label="Качество маршрутизации по департаментам",
                        max_height=430,
                        elem_id="dashboard-department-table",
                    )
                    with gr.Row():
                        triage_job_distribution = gr.Dataframe(
                            headers=DASHBOARD_DISTRIBUTION_HEADERS,
                            value=[],
                            type="array",
                            interactive=False,
                            label="Triage jobs",
                            max_height=240,
                            elem_id="dashboard-triage-job-table",
                        )
                        email_delivery_distribution = gr.Dataframe(
                            headers=DASHBOARD_DISTRIBUTION_HEADERS,
                            value=[],
                            type="array",
                            interactive=False,
                            label="Email-доставки",
                            max_height=240,
                            elem_id="dashboard-email-table",
                        )

        with gr.Column(visible=True, elem_id="ticket-page") as ticket_page:
            with gr.Row(elem_id="ticket-header"):
                back_btn = gr.Button("Назад к очереди", scale=0)
                gr.Markdown("# Support AI · карточка тикета", elem_id="ticket-title")
                refresh_ticket_btn = gr.Button("Обновить карточку", scale=0)
                logout_ticket_btn = gr.Button("Выйти", scale=0)

            action_status = gr.Markdown("", elem_id="action-status")

            with gr.Row(elem_id="ticket-detail-layout"):
                with gr.Column(scale=4, min_width=420, elem_id="messages-panel"):
                    messages = gr.Markdown("### История сообщений")

                with gr.Column(scale=4, min_width=420, elem_id="ticket-card"):
                    gr.Markdown("## Карточка")
                    agent_card = gr.Markdown("### Карточка обращения\nВыберите тикет из очереди.")
                    top3 = gr.Markdown("### Подсказка маршрута", elem_id="top3-list")
                    questions = gr.Markdown("### Вопросы")
                    draft_reply = gr.Textbox(label="Draft reply", lines=6, interactive=False)
                    kb_refs = gr.Markdown("### Материалы базы знаний", elem_id="kb-list")
                    email_deliveries = gr.Markdown("### Email-доставки", elem_id="email-deliveries-list")
                    refresh_deliveries_btn = gr.Button("Обновить email-доставки")

                with gr.Column(scale=3, min_width=360, elem_id="actions-panel"):
                    gr.Markdown("## Действия")
                    with gr.Tabs(elem_id="ticket-actions-tabs"):
                        with gr.Tab("Клиент"):
                            question_text = gr.Textbox(label="Уточняющий вопрос клиенту", lines=5)
                            send_question_btn = gr.Button("Отправить уточнение", variant="primary")
                            reply_text = gr.Textbox(label="Ответ клиенту", lines=7)
                            with gr.Row():
                                use_draft_btn = gr.Button("Вставить draft")
                                send_reply_btn = gr.Button("Отправить ответ", variant="primary")

                        with gr.Tab("Маршрут"):
                            dept_choice = gr.Dropdown(
                                choices=department_choices,
                                label="Справочник dept_id",
                                interactive=True,
                            )
                            final_dept_id = gr.Textbox(
                                label="Финальный dept_id",
                                placeholder="явно выберите или введите dept_id",
                            )
                            assign_reason = gr.Textbox(label="Причина ручного маршрута", lines=4)
                            quality_score = gr.Dropdown(
                                label="Оценка triage",
                                choices=["", "1", "2", "3", "4", "5"],
                                value="",
                            )
                            assign_btn = gr.Button("Зафиксировать маршрут", variant="primary")

                        with gr.Tab("Статус"):
                            new_status = gr.Dropdown(
                                label="Новый статус",
                                choices=TICKET_STATUS_CHOICES,
                                value="in_progress",
                            )
                            status_comment = gr.Textbox(label="Комментарий к статусу", lines=4)
                            status_btn = gr.Button("Изменить статус", variant="primary")
                            close_btn = gr.Button("Закрыть тикет")

                        with gr.Tab("Email"):
                            include_history = gr.Checkbox(label="Включить историю", value=True)
                            mark_waiting_department = gr.Checkbox(label="Поставить waiting_department при успехе", value=True)
                            body_prefix = gr.Textbox(label="Префикс письма", lines=4)
                            escalate_btn = gr.Button("Передать в департамент", variant="primary")

        login_event = login_btn.click(
            login_to_queue_action,
            inputs=[
                backend_url,
                email,
                password,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
            ],
            outputs=[
                token_state,
                user_state,
                login_status,
                dept_choice,
                current_view,
                page_router,
            ],
        )
        login_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket],
            outputs=[browser_session],
            show_progress="hidden",
        )
        login_event.then(
            load_queue_after_navigation_action,
            inputs=[
                token_state,
                backend_url,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
            ],
            outputs=[queue, selected_ticket, queue_state, queue_status],
            show_progress="hidden",
        )

        logout_event = logout_btn.click(
            logout_action,
            outputs=[
                token_state,
                user_state,
                login_status,
                current_view,
                page_router,
            ],
        )
        logout_event.then(clear_session_action, outputs=[browser_session], show_progress="hidden")

        logout_ticket_event = logout_ticket_btn.click(
            logout_action,
            outputs=[
                token_state,
                user_state,
                login_status,
                current_view,
                page_router,
            ],
        )
        logout_ticket_event.then(clear_session_action, outputs=[browser_session], show_progress="hidden")

        logout_dashboard_event = logout_dashboard_btn.click(
            logout_action,
            outputs=[
                token_state,
                user_state,
                login_status,
                current_view,
                page_router,
            ],
        )
        logout_dashboard_event.then(clear_session_action, outputs=[browser_session], show_progress="hidden")

        refresh_queue_btn.click(
            refresh_queue_action,
            inputs=[
                token_state,
                backend_url,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
            ],
            outputs=[queue, selected_ticket, queue_state, queue_status],
        )

        ticket_outputs = [
            agent_card,
            top3,
            questions,
            draft_reply,
            kb_refs,
            messages,
            email_deliveries,
            action_status,
            selected_ticket_state,
            final_dept_id,
        ]
        dashboard_outputs = [
            dashboard_summary,
            dashboard_charts,
            department_stats,
            status_distribution,
            triage_state_distribution,
            triage_job_distribution,
            email_delivery_distribution,
            dashboard_status,
        ]

        open_dashboard_event = dashboard_btn.click(
            open_dashboard_page_action,
            outputs=[dashboard_status, current_view, page_router],
        )
        open_dashboard_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket_state],
            outputs=[browser_session],
            show_progress="hidden",
        )
        open_dashboard_event.then(
            refresh_dashboard_action,
            inputs=[token_state, backend_url, dashboard_days],
            outputs=dashboard_outputs,
            show_progress="hidden",
        )

        dashboard_refresh_btn.click(
            refresh_dashboard_action,
            inputs=[token_state, backend_url, dashboard_days],
            outputs=dashboard_outputs,
        )

        dashboard_back_event = dashboard_back_btn.click(
            back_to_queue_action,
            inputs=[token_state, backend_url, selected_ticket],
            outputs=[dashboard_status, current_view, page_router],
        )
        dashboard_back_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket],
            outputs=[browser_session],
            show_progress="hidden",
        )
        dashboard_back_event.then(
            load_queue_after_navigation_action,
            inputs=[
                token_state,
                backend_url,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
            ],
            outputs=[queue, selected_ticket, queue_state, queue_status],
            show_progress="hidden",
        )

        load_event = demo.load(
            restore_session_action,
            inputs=[browser_session, backend_url],
            outputs=[
                token_state,
                user_state,
                backend_url,
                login_status,
                queue,
                selected_ticket,
                queue_state,
                queue_status,
                current_view,
                *ticket_outputs,
                *dashboard_outputs,
                browser_session,
                page_router,
            ],
            show_progress="hidden",
        )
        load_event.then(
            load_restored_content_action,
            inputs=[
                token_state,
                backend_url,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
                current_view,
                dashboard_days,
                browser_session,
            ],
            outputs=[
                queue,
                selected_ticket,
                queue_state,
                queue_status,
                *ticket_outputs,
                *dashboard_outputs,
                browser_session,
            ],
            show_progress="hidden",
        )

        open_from_queue_event = queue.select(
            open_ticket_from_queue_action,
            inputs=[queue, token_state, backend_url],
            outputs=[
                selected_ticket,
                selected_ticket_state,
                action_status,
                current_view,
                page_router,
            ],
        )
        open_from_queue_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket_state],
            outputs=[browser_session],
            show_progress="hidden",
        )
        open_from_queue_event.then(
            load_ticket_action,
            inputs=[selected_ticket_state, token_state, backend_url],
            outputs=ticket_outputs,
            show_progress="hidden",
        )

        open_ticket_event = open_ticket_btn.click(
            open_ticket_page_action,
            inputs=[selected_ticket, token_state, backend_url],
            outputs=[
                selected_ticket_state,
                action_status,
                current_view,
                page_router,
            ],
        )
        open_ticket_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket_state],
            outputs=[browser_session],
            show_progress="hidden",
        )
        open_ticket_event.then(
            load_ticket_action,
            inputs=[selected_ticket_state, token_state, backend_url],
            outputs=ticket_outputs,
            show_progress="hidden",
        )

        back_event = back_btn.click(
            back_to_queue_action,
            inputs=[token_state, backend_url, selected_ticket],
            outputs=[
                action_status,
                current_view,
                page_router,
            ],
        )
        back_event.then(
            persist_session_action,
            inputs=[token_state, backend_url, current_view, selected_ticket],
            outputs=[browser_session],
            show_progress="hidden",
        )
        back_event.then(
            load_queue_after_navigation_action,
            inputs=[
                token_state,
                backend_url,
                status_filter,
                dept_filter,
                only_new,
                only_needs_review,
                search,
                limit,
                selected_ticket,
            ],
            outputs=[queue, selected_ticket, queue_state, queue_status],
            show_progress="hidden",
        )

        refresh_ticket_btn.click(
            load_ticket_action,
            inputs=[selected_ticket_state, token_state, backend_url],
            outputs=ticket_outputs,
        )

        dept_choice.change(dept_choice_to_text, inputs=[dept_choice], outputs=[final_dept_id])

        assign_btn.click(
            assign_action,
            inputs=[
                selected_ticket_state,
                final_dept_id,
                dept_choice,
                assign_reason,
                quality_score,
                token_state,
                backend_url,
            ],
            outputs=[action_status, messages],
        )

        send_question_event = send_question_btn.click(
            send_question_action,
            inputs=[selected_ticket_state, question_text, token_state, backend_url],
            outputs=[action_status, messages, question_text],
        )
        send_question_event.then(
            load_ticket_preserving_status_action,
            inputs=[selected_ticket_state, token_state, backend_url, action_status],
            outputs=ticket_outputs,
            show_progress="hidden",
        )

        use_draft_btn.click(copy_draft_to_reply, inputs=[draft_reply], outputs=[reply_text])

        send_reply_event = send_reply_btn.click(
            send_reply_action,
            inputs=[selected_ticket_state, reply_text, token_state, backend_url],
            outputs=[action_status, messages, reply_text],
        )
        send_reply_event.then(
            load_ticket_preserving_status_action,
            inputs=[selected_ticket_state, token_state, backend_url, action_status],
            outputs=ticket_outputs,
            show_progress="hidden",
        )

        status_btn.click(
            change_status_action,
            inputs=[selected_ticket_state, new_status, status_comment, token_state, backend_url],
            outputs=[action_status, messages],
        )

        close_btn.click(
            close_ticket_action,
            inputs=[selected_ticket_state, status_comment, token_state, backend_url],
            outputs=[action_status, messages],
        )

        escalate_btn.click(
            escalate_action,
            inputs=[
                selected_ticket_state,
                final_dept_id,
                dept_choice,
                include_history,
                mark_waiting_department,
                body_prefix,
                token_state,
                backend_url,
            ],
            outputs=[action_status, email_deliveries],
        )

        refresh_deliveries_btn.click(
            refresh_deliveries_action,
            inputs=[selected_ticket_state, token_state, backend_url],
            outputs=[email_deliveries, action_status],
        )

    return demo


def main() -> None:
    ensure_localhost_bypasses_proxy()
    app = create_app()
    app.launch(
        server_name=os.getenv("GRADIO_SERVER_NAME", "127.0.0.1"),
        server_port=int(os.getenv("GRADIO_SERVER_PORT", "7860")),
        share=os.getenv("GRADIO_SHARE", "false").lower() in {"1", "true", "yes"},
        theme=create_theme(),
        css=CSS,
    )
