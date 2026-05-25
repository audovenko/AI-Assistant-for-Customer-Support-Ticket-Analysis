from __future__ import annotations

import json
from typing import Any


def build_triage_prompt(message: str, dept_candidates: list[tuple[str, float]],
                        dept_defs_by_id: dict[str, dict[str, Any]], kb_candidates: list[dict[str, Any]]) -> str:
    dept_block = []
    for dept_id, retr_score in dept_candidates:
        d = dept_defs_by_id.get(dept_id, {})
        dept_block.append({
            "dept_id": dept_id,
            "retriever_score": round(float(retr_score), 4),
            "name": d.get("name", ""),
            "short_desc": d.get("short_desc", ""),
            "scope_in": d.get("scope_in", []),
            "scope_out": d.get("scope_out", []),
            "keywords": d.get("keywords", [])[:12],
            "examples": d.get("example_requests", [])[:2],
        })
    kb_block = []
    for k in kb_candidates:
        kb_block.append({
            "kb_id": k.get("kb_id"),
            "title": k.get("title", ""),
            "url": k.get("url", ""),
            "snippet": k.get("snippet", ""),
            "retriever_score": round(float(k.get("score", 0.0)), 4),
        })
    schema = {
        "language": "ru|en",
        "routing": {"predicted_dept_id": "one of dept_candidates[].dept_id",
                    "top3": [{"dept_id": "Dxx", "score": 0.0}]},
        "summary": "1-3 sentences",
        "route_explanation": "short reason for the chosen department",
        "questions": ["3-5 questions"],
        "draft_reply": "short reply",
        "kb_selected": [{"kb_id": "one of kb_candidates[].kb_id", "score": 0.0}],
    }
    prompt = f"""Ты — ассистент службы поддержки для оператора.
Верни СТРОГО JSON (без markdown/текста вокруг), соответствующий схеме ниже.
Не придумывай dept_id и kb_id — выбирай ТОЛЬКО из предоставленных списков.

СХЕМА JSON:
{json.dumps(schema, ensure_ascii=False)}

КАНДИДАТЫ ДЕПАРТАМЕНТОВ (выбирай из них):
{json.dumps(dept_block, ensure_ascii=False)}

КАНДИДАТЫ СТАТЕЙ БАЗЫ ЗНАНИЙ (выбирай из них; можно вернуть 0-3):
{json.dumps(kb_block, ensure_ascii=False)}

Требования:
- routing.top3: ровно 3 разных dept_id из списка кандидатов, score 0..1
- routing.predicted_dept_id должен совпадать с первым элементом top3
- kb_selected: 0..3 разных kb_id из списка кандидатов, score 0..1
- summary: 1-3 предложения
- questions: 3-5 вопросов
- draft_reply: коротко и вежливо, на языке клиента
- Если данных недостаточно, задай более точные уточняющие вопросы и не завышай score в top3 искусственно.

Сообщение клиента:
{message}
"""
    return prompt.strip()
