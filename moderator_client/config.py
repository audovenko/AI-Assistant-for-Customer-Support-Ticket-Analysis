from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_BACKEND_URL = os.getenv("SUPPORT_BACKEND_URL", "http://127.0.0.1:8000")
REQUEST_TIMEOUT_SECONDS = float(os.getenv("GRADIO_BACKEND_TIMEOUT_SECONDS", "20"))

TICKET_STATUSES = [
    "new",
    "in_progress",
    "waiting_customer",
    "waiting_department",
    "resolved",
    "closed",
]

TICKET_STATUS_LABELS = {
    "new": "Новый",
    "in_progress": "В работе",
    "waiting_customer": "Ожидает клиента",
    "waiting_department": "Ожидает департамент",
    "resolved": "Решён",
    "closed": "Закрыт",
}

TICKET_STATUS_CHOICES = [(TICKET_STATUS_LABELS[status], status) for status in TICKET_STATUSES]
TICKET_STATUS_VALUES_BY_LABEL = {label: status for status, label in TICKET_STATUS_LABELS.items()}

EMAIL_DELIVERY_STATUS_LABELS = {
    "pending": "Ожидает отправки",
    "sent": "Отправлено",
    "failed": "Ошибка отправки",
    "skipped": "Пропущено",
}


def ticket_status_label(status: str | None) -> str:
    value = str(status or "").strip()
    return TICKET_STATUS_LABELS.get(value, value or "-")


def ticket_status_value(status: object | None) -> str:
    if isinstance(status, (list, tuple)) and len(status) >= 2:
        status = status[1]
    value = str(status or "").strip()
    return TICKET_STATUS_VALUES_BY_LABEL.get(value, value)


def email_delivery_status_label(status: str | None) -> str:
    value = str(status or "").strip()
    return EMAIL_DELIVERY_STATUS_LABELS.get(value, value or "-")

QUEUE_HEADERS = [
    "ID тикета",
    "Статус",
    "Департамент",
    "Краткое описание",
    "Анализ",
    "Уверенность",
    "Требует проверки",
    "Последняя активность",
    "Последнее сообщение",
]

TOP3_HEADERS = ["Департамент", "Оценка", "Комментарий"]
KB_HEADERS = ["ID материала", "Название", "Оценка", "URL"]
EMAIL_HEADERS = [
    "Создано",
    "Статус",
    "Департамент",
    "Получатель",
    "Тема",
    "ID доставки",
    "Отправлено",
    "Ошибка",
]

DASHBOARD_DEPARTMENT_HEADERS = [
    "Департамент",
    "Предсказано AI",
    "Итоговый маршрут",
    "Feedback",
    "Совпало",
    "Изменено",
    "Точность",
    "Ср. уверенность",
    "Ср. оценка",
]
DASHBOARD_DISTRIBUTION_HEADERS = ["Показатель", "Количество"]

CSS = """
:root {
    --jira-bg: #ffffff;
    --jira-surface: #ffffff;
    --jira-text: #172b4d;
    --jira-muted: #36577f;
    --jira-border: #cfe0ff;
    --jira-soft-blue: #4c86e8;
    --jira-soft-blue-hover: #3f76d4;
    --jira-blue-tint: #e9f2ff;
    --jira-panel-tint: #f8fbff;
    --jira-shadow: 0 10px 28px rgba(76, 134, 232, 0.1);
}

:root,
.gradio-container {
    --body-background-fill: #ffffff !important;
    --background-fill-primary: #ffffff !important;
    --background-fill-secondary: #ffffff !important;
    --block-background-fill: #ffffff !important;
    --block-border-color: #cfe0ff !important;
    --block-info-text-color: #36577f !important;
    --block-label-background-fill: #ffffff !important;
    --block-label-border-color: #cfe0ff !important;
    --block-label-text-color: #36577f !important;
    --input-background-fill: #ffffff !important;
    --input-border-color: #cfe0ff !important;
    --input-placeholder-color: #5c6f95 !important;
    --body-text-color: #172b4d !important;
    --body-text-color-subdued: #36577f !important;
    --border-color-primary: #cfe0ff !important;
    --border-color-accent: #4c86e8 !important;
    --button-primary-background-fill: #4c86e8 !important;
    --button-primary-background-fill-hover: #3f76d4 !important;
    --button-primary-text-color: #ffffff !important;
    --button-secondary-background-fill: #ffffff !important;
    --button-secondary-background-fill-hover: #e9f2ff !important;
    --button-secondary-text-color: #172b4d !important;
    --table-border-color: #cfe0ff !important;
    --table-text-color: #172b4d !important;
    --table-odd-background-fill: #ffffff !important;
    --table-even-background-fill: #fbfaff !important;
    --table-row-focus: #f5f2ff !important;
    --table-radius: 4px !important;
    --code-background-fill: #f1edff !important;
    --shadow-drop: 0 10px 28px rgba(76, 134, 232, 0.1) !important;
}

html,
body,
gradio-app,
.app,
.main,
.wrap,
.contain,
.gradio-container {
    background: var(--jira-bg) !important;
    color: var(--jira-text) !important;
    font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
}

.gradio-container {
    max-width: 100% !important;
    width: 100% !important;
    min-height: 100vh !important;
    padding: 0 !important;
}

.gradio-container > .main,
.gradio-container > .contain,
.gradio-container .app {
    max-width: none !important;
    width: 100% !important;
}

footer {
    display: none !important;
}

#login-page {
    min-height: 100vh;
    padding: 72px 16px 40px;
    background: #ffffff !important;
}

#login-page,
#login-page > div,
#login-page > .gap,
#login-page .styler,
#login-page .gap,
#login-page .form,
#login-page .block,
#login-page .wrap,
#login-page .contain,
#login-page .gradio-row,
#login-page .gradio-column {
    background: #ffffff !important;
    border-color: transparent !important;
    box-shadow: none !important;
}

#login-card {
    width: min(430px, calc(100vw - 32px));
    margin: 0 auto;
    padding: 34px 40px 38px;
    background: var(--jira-surface);
    border: 1px solid var(--jira-border);
    border-radius: 4px;
    box-shadow: var(--jira-shadow);
}

#login-card,
#login-card > div,
#login-card > .gap,
#login-card .styler,
#login-card .gap,
#login-card .form,
#login-card .block,
#login-card .wrap,
#login-card .contain,
#login-card .input-container,
#login-card fieldset {
    background: #ffffff !important;
}

#login-card .block,
#login-card .form {
    border-color: transparent !important;
    box-shadow: none !important;
}

#login-card > .gap {
    gap: 14px;
}

#login-brand,
#login-brand > div,
#login-brand .prose,
#login-brand .md,
#login-brand .wrap,
#login-brand .contain {
    min-height: 48px !important;
    height: auto !important;
    max-height: none !important;
    overflow: visible !important;
    scrollbar-width: none !important;
}

#login-brand::-webkit-scrollbar,
#login-brand *::-webkit-scrollbar {
    display: none !important;
}

#login-brand h2 {
    margin: 0 0 8px;
    color: var(--jira-soft-blue);
    text-align: center;
    font-size: 34px;
    line-height: 1.1;
    font-weight: 800;
    letter-spacing: 0;
}

#login-heading h3 {
    margin: 10px 0 8px;
    color: #0f172a;
    text-align: center;
    font-size: 18px;
    line-height: 1.35;
    font-weight: 700;
    letter-spacing: 0;
}

#login-card label,
#login-card span,
#login-card .block-label,
#queue-page label,
#ticket-page label,
#dashboard-page label {
    color: var(--jira-muted) !important;
    font-weight: 650 !important;
}

#login-card input,
#login-card textarea {
    min-height: 44px !important;
    border-radius: 4px !important;
    border-color: var(--jira-border) !important;
    background: #ffffff !important;
    color: var(--jira-text) !important;
}

#login-card input::placeholder,
#login-card textarea::placeholder {
    color: #5c6f95 !important;
}

#login-card input:focus,
#login-card textarea:focus {
    border-color: var(--jira-soft-blue) !important;
    box-shadow: 0 0 0 2px rgba(47, 111, 219, 0.22) !important;
}

#login-button,
#login-button button {
    width: 100% !important;
    min-height: 46px !important;
}

#login-status {
    min-height: 24px;
    color: #bf2600;
    text-align: center;
}

#queue-page,
#ticket-page,
#dashboard-page {
    width: 100% !important;
    min-height: 100vh;
    padding: 18px 24px;
    background: #ffffff !important;
}

#workspace-header,
#ticket-header,
#dashboard-header,
#filters-panel,
#tickets-panel,
#queue-panel,
#ticket-card,
#messages-panel,
#actions-panel,
#dashboard-summary-panel,
#dashboard-quality-panel,
#dashboard-controls {
    background: var(--jira-surface);
    border: 1px solid var(--jira-border);
    border-radius: 6px;
    box-shadow: 0 1px 4px rgba(76, 134, 232, 0.08);
}

#workspace-header,
#ticket-header,
#dashboard-header {
    align-items: center;
    margin-bottom: 14px;
    padding: 10px 18px;
}

#workspace-title h1,
#ticket-title h1,
#dashboard-title h1 {
    margin: 0;
    color: var(--jira-text);
    font-size: 24px;
    line-height: 1.25;
    font-weight: 750;
    letter-spacing: 0;
}

#queue-layout,
#ticket-detail-layout,
#dashboard-layout {
    width: 100% !important;
    align-items: stretch;
}

#ticket-page {
    overflow-x: hidden !important;
}

#ticket-detail-layout {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr);
    gap: 16px !important;
    overflow-x: hidden !important;
}

@media (min-width: 1200px) {
    #ticket-detail-layout {
        grid-template-columns: minmax(0, 1.05fr) minmax(0, 1.05fr) minmax(320px, 0.85fr);
    }

    #actions-panel {
        grid-column: auto;
    }
}

#ticket-detail-layout > * {
    min-width: 0 !important;
    max-width: 100% !important;
    width: 100% !important;
}

#filters-panel {
    flex: 0 0 300px !important;
    max-width: 340px;
    min-height: calc(100vh - 96px);
    padding: 14px;
    background: var(--jira-panel-tint) !important;
}

#tickets-panel {
    min-height: calc(100vh - 96px);
    padding: 14px;
}

#dashboard-summary-panel,
#dashboard-quality-panel,
#dashboard-controls {
    padding: 14px;
}

#dashboard-layout {
    gap: 16px !important;
    align-items: stretch;
}

#dashboard-status {
    min-height: 42px;
    padding: 8px 10px;
    background: var(--jira-blue-tint);
    border: 1px solid #cce0ff;
    border-radius: 4px;
}

#dashboard-charts {
    margin: 14px 0;
}

.dashboard-charts-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 12px;
    width: 100%;
}

.dashboard-chart-card {
    min-width: 0;
    min-height: 180px;
    overflow: hidden;
    padding: 14px;
    background: #ffffff;
    border: 1px solid var(--jira-border);
    border-radius: 6px;
    box-shadow: 0 1px 4px rgba(76, 134, 232, 0.08);
}

.dashboard-chart-card h3 {
    margin: 0 0 12px;
    color: var(--jira-text);
    font-size: 16px;
    line-height: 1.25;
    font-weight: 750;
}

.dashboard-donut-layout {
    display: flex;
    align-items: center;
    gap: 16px;
}

.dashboard-donut {
    position: relative;
    flex: 0 0 116px;
    width: 116px;
    height: 116px;
    border-radius: 50%;
}

.dashboard-donut::after {
    content: "";
    position: absolute;
    inset: 18px;
    border-radius: 50%;
    background: #ffffff;
    box-shadow: inset 0 0 0 1px var(--jira-border);
}

.dashboard-donut span {
    position: absolute;
    inset: 0;
    z-index: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--jira-text);
    font-weight: 800;
    font-size: 18px;
}

.dashboard-donut-empty {
    background: #eef5ff;
}

.dashboard-chart-legend {
    display: grid;
    gap: 7px;
    color: var(--jira-text);
    font-size: 14px;
    line-height: 1.35;
}

.dashboard-chart-legend p {
    margin: 4px 0 0;
    color: var(--jira-muted);
}

.legend-dot {
    display: inline-block;
    width: 10px;
    height: 10px;
    margin-right: 7px;
    border-radius: 50%;
}

.legend-accepted {
    background: #4c86e8;
}

.legend-rerouted {
    background: #b9a7ff;
}

.dashboard-bar-row {
    display: block;
    min-width: 0;
    margin-bottom: 12px;
    color: var(--jira-text);
    font-size: 13px;
}

.dashboard-bar-head {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: baseline;
    gap: 8px;
    min-width: 0;
    margin-bottom: 6px;
}

.dashboard-bar-label {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.dashboard-bar-track,
.dashboard-stack-track {
    width: 100%;
    height: 10px;
    overflow: hidden;
    border-radius: 999px;
    background: #eef5ff;
}

.dashboard-bar-fill {
    height: 100%;
    border-radius: 999px;
    background: linear-gradient(90deg, #4c86e8, #9bbcff);
}

.dashboard-bar-value {
    color: var(--jira-muted);
    font-size: 12px;
    text-align: right;
    white-space: nowrap;
}

.dashboard-stack-row {
    margin-bottom: 11px;
}

.dashboard-stack-label {
    display: flex;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 5px;
    color: var(--jira-text);
    font-size: 13px;
}

.dashboard-stack-label span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.dashboard-stack-track {
    display: flex;
}

.dashboard-stack-accepted {
    height: 100%;
    background: #4c86e8;
}

.dashboard-stack-rerouted {
    height: 100%;
    background: #b9a7ff;
}

.dashboard-chart-empty {
    display: flex;
    align-items: center;
    min-height: 96px;
    color: var(--jira-muted);
}

#ticket-card,
#messages-panel,
#actions-panel {
    min-height: calc(100vh - 116px);
    max-height: calc(100vh - 116px);
    overflow-x: hidden !important;
    overflow-y: auto !important;
    overflow-wrap: anywhere;
    word-break: normal;
}

#queue-panel,
#ticket-card,
#messages-panel,
#actions-panel {
    padding: 14px;
}

#queue-panel h2,
#filters-panel h2,
#tickets-panel h2,
#ticket-card h2,
#actions-panel h2,
#dashboard-summary-panel h2,
#dashboard-quality-panel h2,
#messages-panel h3,
#ticket-card h3 {
    color: var(--jira-text);
    letter-spacing: 0;
}

button.primary,
#login-button {
    background: var(--jira-soft-blue) !important;
    border-color: var(--jira-soft-blue) !important;
    color: #ffffff !important;
    border-radius: 4px !important;
    font-weight: 650 !important;
}

button.primary:hover,
#login-button:hover {
    background: var(--jira-soft-blue-hover) !important;
    border-color: var(--jira-soft-blue-hover) !important;
}

button:not(.primary) {
    border-radius: 4px !important;
    border-color: var(--jira-border) !important;
    color: var(--jira-text) !important;
    background: #ffffff !important;
}

input,
textarea,
select {
    border-radius: 4px !important;
    background: #ffffff !important;
    color: var(--jira-text) !important;
    border-color: var(--jira-border) !important;
}

.gradio-container .block,
.gradio-container .form,
.gradio-container .input-container,
.gradio-container .table-wrap,
.gradio-container .wrap,
.gradio-container .styler {
    background: #ffffff !important;
    border-color: var(--jira-border) !important;
}

table {
    color: var(--jira-text) !important;
    background: #ffffff !important;
}

th {
    background: #edf5ff !important;
    color: var(--jira-muted) !important;
}

#tickets-table,
#tickets-table *,
#tickets-table table,
#tickets-table thead,
#tickets-table tbody,
#tickets-table tr,
#tickets-table td,
#tickets-table [role="grid"],
#tickets-table [role="row"],
#tickets-table [role="gridcell"] {
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#tickets-table th,
#tickets-table [role="columnheader"] {
    background-color: #eef5ff !important;
    color: var(--jira-muted) !important;
}

#tickets-table tbody tr:nth-child(even),
#tickets-table tbody tr:nth-child(even) td,
#tickets-table [role="row"]:nth-child(even),
#tickets-table [role="row"]:nth-child(even) [role="gridcell"] {
    background-color: #fbfaff !important;
}

#tickets-table tbody tr:hover,
#tickets-table tbody tr:hover td,
#tickets-table [role="row"]:hover,
#tickets-table [role="row"]:hover [role="gridcell"] {
    background-color: #f5f2ff !important;
}

#tickets-table .selected,
#tickets-table [aria-selected="true"],
#tickets-table [data-selected="true"],
#tickets-table .cell-selected,
#tickets-table .range-selected,
#tickets-table .rangeHighlight,
#tickets-table .tabulator-selected,
#tickets-table .tabulator-selected .tabulator-cell,
#tickets-table .tabulator-cell.tabulator-selected,
#tickets-table .tabulator-cell.tabulator-editing {
    background-color: #eeeaff !important;
    color: var(--jira-text) !important;
    box-shadow: none !important;
}

#top3-table,
#kb-table,
#email-deliveries-table,
#top3-table *,
#kb-table *,
#email-deliveries-table *,
#top3-table table,
#kb-table table,
#email-deliveries-table table,
#top3-table thead,
#kb-table thead,
#email-deliveries-table thead,
#top3-table tbody,
#kb-table tbody,
#email-deliveries-table tbody,
#top3-table tr,
#kb-table tr,
#email-deliveries-table tr,
#top3-table td,
#kb-table td,
#email-deliveries-table td,
#top3-table [role="grid"],
#kb-table [role="grid"],
#email-deliveries-table [role="grid"],
#top3-table [role="row"],
#kb-table [role="row"],
#email-deliveries-table [role="row"],
#top3-table [role="gridcell"],
#kb-table [role="gridcell"],
#email-deliveries-table [role="gridcell"] {
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#top3-table th,
#kb-table th,
#email-deliveries-table th,
#top3-table [role="columnheader"],
#kb-table [role="columnheader"],
#email-deliveries-table [role="columnheader"] {
    background-color: #eef5ff !important;
    color: var(--jira-muted) !important;
}

#top3-table tbody tr:nth-child(even),
#kb-table tbody tr:nth-child(even),
#email-deliveries-table tbody tr:nth-child(even),
#top3-table tbody tr:nth-child(even) td,
#kb-table tbody tr:nth-child(even) td,
#email-deliveries-table tbody tr:nth-child(even) td,
#top3-table [role="row"]:nth-child(even),
#kb-table [role="row"]:nth-child(even),
#email-deliveries-table [role="row"]:nth-child(even),
#top3-table [role="row"]:nth-child(even) [role="gridcell"],
#kb-table [role="row"]:nth-child(even) [role="gridcell"],
#email-deliveries-table [role="row"]:nth-child(even) [role="gridcell"] {
    background-color: #fbfaff !important;
}

#top3-table .selected,
#kb-table .selected,
#email-deliveries-table .selected,
#top3-table [aria-selected="true"],
#kb-table [aria-selected="true"],
#email-deliveries-table [aria-selected="true"],
#top3-table [data-selected="true"],
#kb-table [data-selected="true"],
#email-deliveries-table [data-selected="true"],
#top3-table .cell-selected,
#kb-table .cell-selected,
#email-deliveries-table .cell-selected,
#top3-table .range-selected,
#kb-table .range-selected,
#email-deliveries-table .range-selected,
#top3-table .rangeHighlight,
#kb-table .rangeHighlight,
#email-deliveries-table .rangeHighlight,
#top3-table .tabulator-selected,
#kb-table .tabulator-selected,
#email-deliveries-table .tabulator-selected,
#top3-table .tabulator-selected .tabulator-cell,
#kb-table .tabulator-selected .tabulator-cell,
#email-deliveries-table .tabulator-selected .tabulator-cell,
#top3-table .tabulator-cell.tabulator-selected,
#kb-table .tabulator-cell.tabulator-selected,
#email-deliveries-table .tabulator-cell.tabulator-selected,
#top3-table .tabulator-cell.tabulator-editing,
#kb-table .tabulator-cell.tabulator-editing,
#email-deliveries-table .tabulator-cell.tabulator-editing {
    background-color: #eeeaff !important;
    color: var(--jira-text) !important;
    box-shadow: none !important;
}

#tickets-panel .tabulator,
#tickets-panel .tabulator-tableholder,
#tickets-panel .tabulator-table {
    background: #ffffff !important;
}

#tickets-panel .tabulator-row,
#tickets-panel .tabulator-row .tabulator-cell {
    background: #ffffff !important;
    color: var(--jira-text) !important;
}

#tickets-panel .tabulator-row.tabulator-row-even,
#tickets-panel .tabulator-row.tabulator-row-even .tabulator-cell {
    background: #fbfaff !important;
}

#tickets-panel .tabulator-row.tabulator-row-odd,
#tickets-panel .tabulator-row.tabulator-row-odd .tabulator-cell {
    background: #ffffff !important;
}

#tickets-panel .tabulator-row.tabulator-selected,
#tickets-panel .tabulator-row.tabulator-selected .tabulator-cell,
#tickets-panel .tabulator-row .tabulator-cell.tabulator-selected,
#tickets-panel .tabulator-row .tabulator-cell.tabulator-editing {
    background: #eeeaff !important;
    color: var(--jira-text) !important;
}

.tabulator-row.tabulator-selected,
.tabulator-row.tabulator-selected .tabulator-cell,
.tabulator-row .tabulator-cell.tabulator-selected,
.tabulator-row .tabulator-cell.tabulator-editing {
    background: #e9f2ff !important;
    color: var(--jira-text) !important;
}

#tickets-panel .tabulator-row {
    cursor: pointer;
}

#tickets-panel .tabulator-row:hover,
#tickets-panel .tabulator-row:hover .tabulator-cell {
    background: #f5f2ff !important;
    color: var(--jira-text) !important;
}

.gradio-container .selected,
.gradio-container [aria-selected="true"] {
    background: #e9f2ff !important;
    color: var(--jira-text) !important;
    border-color: #8fbaff !important;
}

#filters-panel .selected,
#filters-panel [aria-selected="true"],
#filters-panel input[type="checkbox"]:checked + span,
#filters-panel label:has(input[type="checkbox"]:checked) {
    background: #e9f2ff !important;
    color: var(--jira-text) !important;
    border-color: #8fbaff !important;
}

#filters-panel input[type="checkbox"] {
    accent-color: var(--jira-soft-blue);
}

#ticket-card textarea {
    font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

#top3-list,
#kb-list,
#email-deliveries-list {
    padding: 10px 12px;
    background: #ffffff !important;
    border: 1px solid var(--jira-border);
    border-radius: 6px;
}

#top3-list *,
#kb-list *,
#email-deliveries-list *,
#ticket-card .prose,
#messages-panel .prose {
    max-width: 100% !important;
    white-space: normal !important;
    overflow-wrap: anywhere !important;
}

#ticket-card code {
    background: #f1edff !important;
    color: var(--jira-text) !important;
    border: 1px solid #d9d0ff !important;
    border-radius: 3px !important;
    padding: 1px 4px !important;
}

#dashboard-page code {
    background: #f1edff !important;
    color: var(--jira-text) !important;
    border: 1px solid #d9d0ff !important;
    border-radius: 3px !important;
    padding: 1px 4px !important;
}

#dashboard-page table,
#dashboard-page thead,
#dashboard-page tbody,
#dashboard-page tr,
#dashboard-page td,
#dashboard-page .table-wrap,
#dashboard-page .tabulator,
#dashboard-page .tabulator-tableholder,
#dashboard-page .tabulator-table,
#dashboard-page [role="grid"] {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#dashboard-page th,
#dashboard-page .tabulator-header,
#dashboard-page .tabulator-headers,
#dashboard-page .tabulator-col,
#dashboard-page .tabulator-col-content,
#dashboard-page [role="columnheader"] {
    background: #eef5ff !important;
    background-color: #eef5ff !important;
    color: var(--jira-muted) !important;
    border-color: var(--jira-border) !important;
}

#dashboard-page .tabulator-row,
#dashboard-page .tabulator-row .tabulator-cell,
#dashboard-page tbody tr,
#dashboard-page tbody tr td,
#dashboard-page [role="row"],
#dashboard-page [role="gridcell"] {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
    border-color: var(--jira-border) !important;
    box-shadow: none !important;
}

#dashboard-page .tabulator-row.tabulator-row-even,
#dashboard-page .tabulator-row.tabulator-row-even .tabulator-cell,
#dashboard-page tbody tr:nth-child(even),
#dashboard-page tbody tr:nth-child(even) td,
#dashboard-page [role="row"]:nth-child(even),
#dashboard-page [role="row"]:nth-child(even) [role="gridcell"] {
    background: #fbfaff !important;
    background-color: #fbfaff !important;
    color: var(--jira-text) !important;
}

#dashboard-page .tabulator-row.tabulator-row-odd,
#dashboard-page .tabulator-row.tabulator-row-odd .tabulator-cell,
#dashboard-page tbody tr:nth-child(odd),
#dashboard-page tbody tr:nth-child(odd) td {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#dashboard-page .tabulator-row:hover,
#dashboard-page .tabulator-row:hover .tabulator-cell,
#dashboard-page tbody tr:hover,
#dashboard-page tbody tr:hover td,
#dashboard-page [role="row"]:hover,
#dashboard-page [role="row"]:hover [role="gridcell"] {
    background: #f5f2ff !important;
    background-color: #f5f2ff !important;
    color: var(--jira-text) !important;
}

#dashboard-page .selected,
#dashboard-page [aria-selected="true"],
#dashboard-page [data-selected="true"],
#dashboard-page .cell-selected,
#dashboard-page .range-selected,
#dashboard-page .rangeHighlight,
#dashboard-page .tabulator-row.tabulator-selected,
#dashboard-page .tabulator-row.tabulator-selected .tabulator-cell,
#dashboard-page .tabulator-cell.tabulator-selected,
#dashboard-page .tabulator-cell.tabulator-editing {
    background: #eeeaff !important;
    background-color: #eeeaff !important;
    color: var(--jira-text) !important;
    border-color: #d9d0ff !important;
    box-shadow: none !important;
}

#queue-page .virtual-table-viewport,
#ticket-page .virtual-table-viewport,
#dashboard-page .virtual-table-viewport,
#queue-page .virtual-body,
#ticket-page .virtual-body,
#dashboard-page .virtual-body {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#queue-page .virtual-row,
#ticket-page .virtual-row,
#dashboard-page .virtual-row {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#queue-page .virtual-row.row-odd,
#ticket-page .virtual-row.row-odd,
#dashboard-page .virtual-row.row-odd {
    background: #fbfaff !important;
    background-color: #fbfaff !important;
    color: var(--jira-text) !important;
}

#queue-page .virtual-row:hover,
#ticket-page .virtual-row:hover,
#dashboard-page .virtual-row:hover {
    background: #f5f2ff !important;
    background-color: #f5f2ff !important;
    color: var(--jira-text) !important;
}

#queue-page .body-cell,
#ticket-page .body-cell,
#dashboard-page .body-cell,
#queue-page .body-cell .cell-wrap,
#ticket-page .body-cell .cell-wrap,
#dashboard-page .body-cell .cell-wrap {
    background: transparent !important;
    background-color: transparent !important;
    color: var(--jira-text) !important;
}

#queue-page .header-cell,
#ticket-page .header-cell,
#dashboard-page .header-cell,
#queue-page .row-number-header,
#ticket-page .row-number-header,
#dashboard-page .row-number-header {
    background: #eef5ff !important;
    background-color: #eef5ff !important;
    color: var(--jira-muted) !important;
}

#queue-page .body-cell.cell-selected,
#ticket-page .body-cell.cell-selected,
#dashboard-page .body-cell.cell-selected {
    background: #eeeaff !important;
    background-color: #eeeaff !important;
    color: var(--jira-text) !important;
}

#dashboard-status-table .tabulator-row,
#dashboard-triage-state-table .tabulator-row,
#dashboard-department-table .tabulator-row,
#dashboard-triage-job-table .tabulator-row,
#dashboard-email-table .tabulator-row,
#dashboard-status-table .tabulator-cell,
#dashboard-triage-state-table .tabulator-cell,
#dashboard-department-table .tabulator-cell,
#dashboard-triage-job-table .tabulator-cell,
#dashboard-email-table .tabulator-cell {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: var(--jira-text) !important;
}

#dashboard-status-table .tabulator-row-even,
#dashboard-triage-state-table .tabulator-row-even,
#dashboard-department-table .tabulator-row-even,
#dashboard-triage-job-table .tabulator-row-even,
#dashboard-email-table .tabulator-row-even,
#dashboard-status-table .tabulator-row-even .tabulator-cell,
#dashboard-triage-state-table .tabulator-row-even .tabulator-cell,
#dashboard-department-table .tabulator-row-even .tabulator-cell,
#dashboard-triage-job-table .tabulator-row-even .tabulator-cell,
#dashboard-email-table .tabulator-row-even .tabulator-cell {
    background: #fbfaff !important;
    background-color: #fbfaff !important;
}

#action-status {
    min-height: 42px;
    padding: 8px 10px;
    background: var(--jira-blue-tint);
    border: 1px solid #cce0ff;
    border-radius: 4px;
}
"""
