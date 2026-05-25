from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from moderator_client.config import email_delivery_status_label, ticket_status_label
from moderator_client.departments import department_display


def parse_quality_score(raw: str | int | float | None) -> int | None:
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if 1 <= value <= 5 else None


def compact_text(value: Any, limit: int = 150) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def format_dt(value: str | None) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(value)


def format_confidence(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


def format_percent(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(value)


def safe_text(value: Any) -> str:
    return html.escape(str(value or "").strip())


def markdown_quote(value: Any) -> str:
    text = safe_text(value)
    if not text:
        return "> "
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


TRIAGE_STATE_LABELS = {
    "ready": "Анализ актуален",
    "not_started": "Triage ещё не запускался",
    "pending": "Triage поставлен в очередь",
    "processing": "Triage выполняется",
    "failed": "Последняя попытка triage завершилась ошибкой",
    "stale": "Показан предыдущий анализ, новая версия ещё не готова",
    "stale_pending": "Показан предыдущий анализ, новая версия стоит в очереди",
    "stale_processing": "Показан предыдущий анализ, новая версия выполняется",
    "stale_failed": "Показан предыдущий анализ, новая попытка triage завершилась ошибкой",
}


def triage_state_label(state: Any) -> str:
    value = str(state or "not_started")
    return TRIAGE_STATE_LABELS.get(value, value)


def render_triage_state(payload: dict[str, Any]) -> str:
    state = str(payload.get("triage_state") or "not_started")
    label = triage_state_label(state)
    latest_message_id = payload.get("latest_message_id")
    triage_message_id = payload.get("triage_message_id")
    job_id = payload.get("latest_triage_job_id")
    job_status = payload.get("latest_triage_job_status")
    job_error = payload.get("latest_triage_job_error")
    triaged_at = format_dt(payload.get("triaged_at"))

    lines = [f"**Состояние анализа:** {safe_text(label)}."]
    if state != "ready":
        lines.append("Нажмите **«Обновить карточку»** позже, чтобы забрать свежий результат.")
    if triaged_at:
        lines.append(f"Последний готовый анализ: {safe_text(triaged_at)}.")
    if latest_message_id:
        lines.append(f"Последнее сообщение: `{safe_text(latest_message_id)}`.")
    if triage_message_id and triage_message_id != latest_message_id:
        lines.append(f"Карточка построена по сообщению: `{safe_text(triage_message_id)}`.")
    if job_id:
        job_text = f"Последний triage job: `{safe_text(job_id)}`"
        if job_status:
            job_text += f" · статус `{safe_text(job_status)}`"
        lines.append(job_text + ".")
    if job_error:
        lines.append(f"Ошибка triage: `{safe_text(job_error)}`.")
    return "\n".join(lines)


def queue_table(rows: list[dict[str, Any]], dept_display_map: dict[str, str] | None = None) -> list[list[str]]:
    table: list[list[str]] = []
    for item in rows:
        table.append(
            [
                str(item.get("id") or ""),
                ticket_status_label(item.get("status")),
                department_display(item.get("assigned_dept_id"), dept_display_map),
                compact_text(item.get("summary"), 110),
                triage_state_label(item.get("triage_state")),
                format_confidence(item.get("confidence")),
                "да" if item.get("needs_review") else "нет",
                format_dt(item.get("last_activity_at")),
                compact_text(item.get("latest_message_preview"), 130),
            ]
        )
    return table


def render_top3(card: dict[str, Any], dept_display_map: dict[str, str] | None = None) -> str:
    routing = card.get("routing") or {}
    items = [item for item in routing.get("top3") or [] if isinstance(item, dict)]
    if not items:
        return "### Подсказка маршрута\nНет предложенных направлений."

    lines = ["### Подсказка маршрута"]
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        comment = item.get("comment") or item.get("reason") or item.get("why") or ""
        dept_id = safe_text(department_display(item.get("dept_id"), dept_display_map) or "-")
        score = safe_text(format_confidence(item.get("score")) or "-")
        lines.append(f"**{index}. `{dept_id}`** · оценка `{score}`")
        if comment:
            lines.append(markdown_quote(comment))
    return "\n\n".join(lines)


def render_kb_refs(card: dict[str, Any]) -> str:
    items = [item for item in card.get("kb_refs") or [] if isinstance(item, dict)]
    if not items:
        return "### Материалы базы знаний\nНет подходящих материалов базы знаний."

    lines = ["### Материалы базы знаний"]
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        kb_id = safe_text(item.get("kb_id") or "-")
        title = safe_text(item.get("title") or "Без названия")
        score = safe_text(format_confidence(item.get("score")) or "-")
        url = safe_text(item.get("url") or "")
        lines.append(f"**{index}. `{kb_id}`** · оценка `{score}`")
        lines.append(title)
        if url:
            lines.append(url)
    return "\n\n".join(lines)


def render_questions(card: dict[str, Any]) -> str:
    questions = [str(item).strip() for item in card.get("questions") or [] if str(item).strip()]
    if not questions:
        return "### Вопросы\nНет предложенных вопросов."
    lines = ["### Вопросы"]
    lines.extend(f"- {safe_text(item)}" for item in questions)
    return "\n".join(lines)


def render_agent_card(
    payload: dict[str, Any],
    dept_display_map: dict[str, str] | None = None,
) -> tuple[str, str, str, str, str]:
    card = payload.get("agent_card") or {}
    state_md = render_triage_state(payload)
    if not payload.get("triage_run_id") or not card:
        return (
            "### Анализ\n"
            f"{state_md}",
            "### Подсказка маршрута\nАнализ пока недоступен.",
            "### Вопросы\nАнализ пока недоступен.",
            "",
            "### Материалы базы знаний\nАнализ пока недоступен.",
        )

    routing = card.get("routing") or {}
    confidence = format_confidence(routing.get("confidence"))
    needs_review = "да" if routing.get("needs_review") else "нет"
    summary = safe_text(card.get("summary") or "Summary не сформирован.")
    triage_run_id = safe_text(payload.get("triage_run_id"))

    markdown = (
        "### Карточка обращения\n"
        f"{state_md}\n\n"
        f"**Краткое описание:** {summary}\n\n"
        f"**Уверенность:** `{confidence or '-'}`  \n"
        f"**Требует проверки:** `{needs_review}`  \n"
        f"**Triage run:** `{triage_run_id}`"
    )
    return (
        markdown,
        render_top3(card, dept_display_map),
        render_questions(card),
        str(card.get("draft_reply") or ""),
        render_kb_refs(card),
    )


def render_messages(messages: list[dict[str, Any]]) -> str:
    if not messages:
        return "### История сообщений\nСообщений пока нет."

    labels = {
        "customer": "customer",
        "operator": "operator",
        "agent": "agent",
        "system": "system",
    }
    blocks = ["### История сообщений"]
    for item in messages:
        author_type = str(item.get("author_type") or "unknown")
        label = labels.get(author_type, author_type)
        created_at = format_dt(item.get("created_at"))
        blocks.append(f"**{safe_text(created_at)} · {safe_text(label)}**\n\n{markdown_quote(item.get('content'))}")
    return "\n\n---\n\n".join(blocks)


def render_email_deliveries(rows: list[dict[str, Any]], dept_display_map: dict[str, str] | None = None) -> str:
    if not rows:
        return "### Email-доставки\nИстории email-доставок пока нет."

    lines = ["### Email-доставки"]
    for index, item in enumerate(rows, start=1):
        status = safe_text(email_delivery_status_label(item.get("status")))
        dept_id = safe_text(department_display(item.get("dept_id"), dept_display_map) or "-")
        created_at = safe_text(format_dt(item.get("created_at")) or "-")
        to_email = safe_text(item.get("to_email") or "-")
        subject = safe_text(item.get("subject") or "-")
        delivery_id = safe_text(item.get("id") or "-")
        sent_at = safe_text(format_dt(item.get("sent_at")) or "-")
        error = safe_text(item.get("last_error") or "")

        lines.append(f"**{index}. `{status}`** · департамент `{dept_id}` · {created_at}")
        lines.append(f"Получатель: `{to_email}`")
        lines.append(f"Тема: {subject}")
        lines.append(f"ID доставки: `{delivery_id}`")
        lines.append(f"Отправлено: {sent_at}")
        if error:
            lines.append(f"Ошибка: {error}")
    return "\n\n".join(lines)


def render_dashboard_summary(stats: dict[str, Any]) -> str:
    if not stats:
        return "## Дашборд качества\nДанные ещё не загружены."

    window_days = int(stats.get("window_days") or 0)
    period = "за всё время" if window_days == 0 else f"за {window_days} дн."
    generated_at = format_dt(stats.get("generated_at"))
    manual_total = int(stats.get("manual_feedback_total") or 0)
    feedback_comparison_total = int(stats.get("feedback_comparison_total") or 0)
    route_total = int(stats.get("current_route_comparison_total") or 0)

    lines = [
        "## Дашборд качества AI-ассистента",
        f"Период: **{safe_text(period)}**. Обновлено: {safe_text(generated_at or '-')}.",
        "",
        "| Метрика | Значение |",
        "| --- | ---: |",
        f"| Всего тикетов | {int(stats.get('total_tickets') or 0)} |",
        f"| Активные тикеты | {int(stats.get('active_tickets') or 0)} |",
        f"| Закрытые тикеты | {int(stats.get('closed_tickets') or 0)} |",
        f"| Тикеты с готовым triage | {int(stats.get('tickets_with_triage') or 0)} |",
        f"| Покрытие triage | {format_percent(stats.get('triage_coverage'))} |",
        f"| Средняя уверенность | {format_confidence(stats.get('avg_confidence')) or '-'} |",
        f"| Needs review | {int(stats.get('needs_review_count') or 0)} ({format_percent(stats.get('needs_review_rate'))}) |",
        f"| Feedback по маршрутам | {manual_total} |",
        f"| Сравнимый feedback | {feedback_comparison_total} |",
        f"| Качество по feedback | {format_percent(stats.get('feedback_accuracy')) if feedback_comparison_total else '-'} |",
        f"| Совпадение AI top1 с текущим маршрутом | {format_percent(stats.get('current_route_match_rate')) if route_total else '-'} |",
        f"| Средняя оценка triage модератором | {format_confidence(stats.get('avg_quality_score')) or '-'} |",
    ]
    lines.append("")
    lines.append(
        "Качество по feedback считается по ручным фиксациям маршрута: "
        "`предсказанный департамент == итоговый департамент`. "
        "Совпадение с текущим маршрутом является прокси-метрикой и зависит от заполненности `assigned_dept_id`."
    )
    return "\n".join(lines)


def render_distribution_table(values: dict[str, Any] | None, labeler=None) -> list[list[str]]:
    rows: list[list[str]] = []
    for key, value in sorted((values or {}).items(), key=lambda item: str(item[0])):
        label = labeler(key) if labeler else str(key)
        rows.append([label, str(value)])
    return rows


def render_department_stats_table(stats: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in stats.get("departments") or []:
        dept_id = item.get("dept_id") or "-"
        name = item.get("name")
        dept = f"{dept_id} | {name}" if name else str(dept_id)
        rows.append(
            [
                dept,
                str(item.get("predicted_count") or 0),
                str(item.get("final_count") or 0),
                str(item.get("feedback_total") or 0),
                str(item.get("accepted_count") or 0),
                str(item.get("rerouted_count") or 0),
                format_percent(item.get("accuracy")),
                format_confidence(item.get("avg_confidence")) or "-",
                format_confidence(item.get("avg_quality_score")) or "-",
            ]
        )
    return rows


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _chart_percent(value: int, total: int) -> str:
    if total <= 0:
        return "0.0%"
    return f"{value / total * 100:.1f}%"


def _render_bar_chart(
    title: str,
    values: dict[str, Any] | None,
    labeler=None,
    *,
    limit: int = 6,
    empty_text: str = "Данных пока нет",
) -> str:
    items = [(str(key), _as_int(value)) for key, value in (values or {}).items()]
    items = [(key, value) for key, value in items if value > 0]
    items.sort(key=lambda item: (-item[1], item[0]))
    total = sum(value for _, value in items)
    max_value = max((value for _, value in items), default=0)

    rows: list[str] = []
    for key, value in items[:limit]:
        label = labeler(key) if labeler else key
        width = 0 if max_value <= 0 else round(value / max_value * 100, 2)
        label_text = safe_text(label)
        rows.append(
            '<div class="dashboard-bar-row">'
            '<div class="dashboard-bar-head">'
            f'<div class="dashboard-bar-label" title="{label_text}">{label_text}</div>'
            f'<div class="dashboard-bar-value">{value} · {_chart_percent(value, total)}</div>'
            '</div>'
            '<div class="dashboard-bar-track">'
            f'<div class="dashboard-bar-fill" style="width:{width}%"></div>'
            '</div>'
            '</div>'
        )

    body = "\n".join(rows) if rows else f'<div class="dashboard-chart-empty">{safe_text(empty_text)}</div>'
    return (
        '<section class="dashboard-chart-card">'
        f'<h3>{safe_text(title)}</h3>'
        f'{body}'
        '</section>'
    )


def _render_route_feedback_donut(stats: dict[str, Any]) -> str:
    accepted = _as_int(stats.get("accepted_routes"))
    rerouted = _as_int(stats.get("rerouted_routes"))
    total = accepted + rerouted
    accepted_percent = 0 if total <= 0 else round(accepted / total * 100, 1)
    rerouted_percent = 0 if total <= 0 else round(rerouted / total * 100, 1)

    if total <= 0:
        donut = (
            '<div class="dashboard-donut dashboard-donut-empty">'
            '<span>0</span>'
            '</div>'
        )
        subtitle = "Нет сравнимых ручных фиксаций маршрута"
    else:
        donut = (
            '<div class="dashboard-donut" '
            f'style="background: conic-gradient(#4c86e8 0 {accepted_percent}%, #b9a7ff {accepted_percent}% 100%);">'
            f'<span>{accepted_percent:.1f}%</span>'
            '</div>'
        )
        subtitle = f"Сравнимых фиксаций: {total}"

    return (
        '<section class="dashboard-chart-card dashboard-route-card">'
        '<h3>Совпадение AI и финального маршрута</h3>'
        '<div class="dashboard-donut-layout">'
        f'{donut}'
        '<div class="dashboard-chart-legend">'
        f'<div><span class="legend-dot legend-accepted"></span>Маршрут подтверждён: <strong>{accepted}</strong> '
        f'({accepted_percent:.1f}%)</div>'
        f'<div><span class="legend-dot legend-rerouted"></span>Маршрут изменён: <strong>{rerouted}</strong> '
        f'({rerouted_percent:.1f}%)</div>'
        f'<p>{safe_text(subtitle)}</p>'
        '</div>'
        '</div>'
        '</section>'
    )


def _render_department_route_bars(stats: dict[str, Any]) -> str:
    departments = []
    for item in stats.get("departments") or []:
        accepted = _as_int(item.get("accepted_count"))
        rerouted = _as_int(item.get("rerouted_count"))
        total = accepted + rerouted
        if total <= 0:
            continue
        dept_id = item.get("dept_id") or "-"
        name = item.get("name")
        label = f"{dept_id} | {name}" if name else str(dept_id)
        departments.append((label, accepted, rerouted, total))

    departments.sort(key=lambda item: (-item[3], item[0]))
    rows: list[str] = []
    for label, accepted, rerouted, total in departments[:6]:
        accepted_width = round(accepted / total * 100, 2)
        rerouted_width = 100 - accepted_width
        rows.append(
            '<div class="dashboard-stack-row">'
            '<div class="dashboard-stack-label">'
            f'<span>{safe_text(label)}</span><strong>{total}</strong>'
            '</div>'
            '<div class="dashboard-stack-track">'
            f'<div class="dashboard-stack-accepted" style="width:{accepted_width}%"></div>'
            f'<div class="dashboard-stack-rerouted" style="width:{rerouted_width}%"></div>'
            '</div>'
            '</div>'
        )

    body = "\n".join(rows) if rows else '<div class="dashboard-chart-empty">Нет ручных фиксаций по департаментам</div>'
    return (
        '<section class="dashboard-chart-card dashboard-stack-card">'
        '<h3>Ручные фиксации по департаментам</h3>'
        f'{body}'
        '</section>'
    )


def render_dashboard_charts(stats: dict[str, Any]) -> str:
    if not stats:
        return (
            '<div class="dashboard-charts-grid">'
            '<section class="dashboard-chart-card">'
            '<h3>Графики</h3>'
            '<div class="dashboard-chart-empty">Данные ещё не загружены</div>'
            '</section>'
            '</div>'
        )

    return (
        '<div class="dashboard-charts-grid">'
        f'{_render_route_feedback_donut(stats)}'
        f'{_render_bar_chart("Статусы тикетов", stats.get("tickets_by_status"), ticket_status_label)}'
        f'{_render_bar_chart("Состояния анализа", stats.get("triage_state_counts"), triage_state_label)}'
        f'{_render_bar_chart("Triage jobs", stats.get("triage_jobs_by_status"))}'
        f'{_render_bar_chart("Email-доставки", stats.get("email_deliveries_by_status"), email_delivery_status_label)}'
        f'{_render_department_route_bars(stats)}'
        '</div>'
    )


def render_dashboard(
    stats: dict[str, Any],
) -> tuple[str, str, list[list[str]], list[list[str]], list[list[str]], list[list[str]], list[list[str]]]:
    return (
        render_dashboard_summary(stats),
        render_dashboard_charts(stats),
        render_department_stats_table(stats),
        render_distribution_table(stats.get("tickets_by_status"), ticket_status_label),
        render_distribution_table(stats.get("triage_state_counts"), triage_state_label),
        render_distribution_table(stats.get("triage_jobs_by_status")),
        render_distribution_table(stats.get("email_deliveries_by_status"), email_delivery_status_label),
    )
