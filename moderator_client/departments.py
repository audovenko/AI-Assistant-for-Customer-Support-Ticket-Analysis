from __future__ import annotations

import json
from typing import Any

from moderator_client.config import PROJECT_ROOT


def department_choice(item: dict[str, Any]) -> str:
    dept_id = str(item.get("dept_id") or "").strip()
    name = str(item.get("name") or "").strip()
    if not dept_id:
        return ""
    return f"{dept_id} | {name}" if name else dept_id


def department_display(dept_id: str | None, display_map: dict[str, str] | None = None) -> str:
    value = str(dept_id or "").strip()
    if not value:
        return ""
    return (display_map or {}).get(value, value)


def department_display_map_from_rows(rows: list[dict[str, Any]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in rows:
        dept_id = str(item.get("dept_id") or "").strip()
        choice = department_choice(item)
        if dept_id and choice:
            result[dept_id] = choice
    return result


def department_choices_from_rows(rows: list[dict[str, Any]]) -> list[str]:
    choices = [department_choice(item) for item in rows]
    return [choice for choice in choices if choice]


def load_department_choices_from_file() -> list[str]:
    rows = load_department_rows_from_file()
    if not rows:
        return []

    def sort_key(item: dict[str, Any]) -> tuple[int, str]:
        priority = item.get("priority")
        return (int(priority) if isinstance(priority, int) else 9999, str(item.get("dept_id") or ""))

    return department_choices_from_rows(sorted(rows, key=sort_key))


def load_department_display_map_from_file() -> dict[str, str]:
    return department_display_map_from_rows(load_department_rows_from_file())


def load_department_rows_from_file() -> list[dict[str, Any]]:
    path = PROJECT_ROOT / "departments.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def normalize_dept_id(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    value = value.split("|", 1)[0].strip()
    return value.split(" ", 1)[0].strip()
