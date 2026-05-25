from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_DATASET = PROJECT_ROOT / "tests" / "fixtures" / "synthetic_triage_dataset_70.json"
DEFAULT_FULL_OUT_DIR = PROJECT_ROOT / "results" / "triage_full_pipeline"

CASE_CSV_FIELDS = [
    "case_id",
    "case_type",
    "content",
    "expected_dept_id",
    "acceptable_dept_ids",
    "llm_selected_dept_id",
    "llm_selected_dept_name",
    "llm_top1_correct",
    "rag_top3_dept_ids",
    "rag_top3_contains_expected",
    "expected_kb_ids",
    "retrieved_kb_ids",
    "card_kb_ids",
    "kb_hit",
    "confidence",
    "needs_review",
    "expected_needs_review",
    "needs_review_match",
    "summary",
    "route_explanation",
    "clarifying_questions",
    "draft_reply",
    "kb_refs",
    "triage_status",
    "error",
    "llm_error",
    "llm_used",
    "model",
    "latency_ms",
    "ticket_id",
    "message_id",
    "triage_run_id",
    "raw_agent_card",
    "raw_llm_output",
]


def _ensure_stdout_utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    except AttributeError:
        pass


def _as_str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [str(item) for item in raw if item is not None and str(item)]
    return [str(raw)]


def _case_messages(case: dict[str, Any]) -> list[dict[str, str]]:
    raw_messages = case.get("customer_messages") or []
    messages: list[dict[str, str]] = []
    if isinstance(raw_messages, list):
        for item in raw_messages:
            if isinstance(item, str):
                content = item.strip()
                author_type = "customer"
            elif isinstance(item, dict):
                content = str(item.get("content") or item.get("text") or "").strip()
                author_type = str(item.get("author_type") or "customer").strip() or "customer"
            else:
                continue
            if content:
                messages.append({"author_type": author_type, "content": content})

    if messages:
        return messages

    content = _case_content(case)
    return [{"author_type": "customer", "content": content}] if content else []


def _case_content(case: dict[str, Any]) -> str:
    for key in ("content", "text"):
        value = case.get(key)
        if value:
            return str(value).strip()

    ingest_payload = case.get("ingest_payload")
    if isinstance(ingest_payload, dict) and ingest_payload.get("content"):
        return str(ingest_payload["content"]).strip()

    messages = []
    for item in case.get("customer_messages") or []:
        if isinstance(item, str):
            messages.append(item)
        elif isinstance(item, dict) and item.get("content"):
            messages.append(str(item["content"]))
    return "\n".join(message.strip() for message in messages if message.strip())


def _acceptable_dept_ids(case: dict[str, Any]) -> list[str]:
    acceptable = _as_str_list(case.get("acceptable_dept_ids"))
    expected = str(case.get("expected_dept_id") or "")
    if expected and expected not in acceptable:
        acceptable.insert(0, expected)
    return acceptable


def load_dataset(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Dataset must be a JSON list")
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Dataset item #{index} must be an object")
        if not item.get("id"):
            raise ValueError(f"Dataset item #{index} is missing id")
        if not item.get("expected_dept_id"):
            raise ValueError(f"Dataset item #{index} is missing expected_dept_id")
        content = _case_content(item)
        if not content:
            raise ValueError(f"Dataset item #{index} is missing text/content")
        item["text"] = content
        item.setdefault("content", content)
        item.setdefault("expected_kb_ids", [])
        item.setdefault("acceptable_dept_ids", _acceptable_dept_ids(item))
    return data


def _normalize_dept_candidates(raw: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw or []:
        if isinstance(item, dict):
            dept_id = item.get("dept_id")
            score = item.get("score", 0.0)
        elif isinstance(item, (list, tuple)) and item:
            dept_id = item[0]
            score = item[1] if len(item) > 1 else 0.0
        else:
            continue
        if dept_id:
            normalized.append({"dept_id": str(dept_id), "score": float(score or 0.0)})
    return normalized


def _normalize_kb_candidates(raw: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        kb_id = item.get("kb_id") or item.get("id")
        if kb_id:
            normalized.append({"kb_id": str(kb_id), "score": float(item.get("score") or 0.0)})
    return normalized


def evaluate_predictions(
    cases: list[dict[str, Any]],
    predictions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case["id"])
        prediction = predictions.get(case_id)
        if prediction is None:
            raise ValueError(f"No prediction for case {case_id}")

        dept_candidates = _normalize_dept_candidates(prediction.get("dept_candidates"))
        kb_candidates = _normalize_kb_candidates(prediction.get("kb_candidates"))

        predicted_top3 = [item["dept_id"] for item in dept_candidates[:3]]
        predicted_top1 = predicted_top3[0] if predicted_top3 else None
        expected_dept_id = str(case["expected_dept_id"])
        acceptable_dept_ids = _acceptable_dept_ids(case)
        expected_kb_ids = [str(item) for item in case.get("expected_kb_ids") or []]
        predicted_kb_ids = [item["kb_id"] for item in kb_candidates]

        kb_hit = None
        if expected_kb_ids:
            kb_hit = bool(set(expected_kb_ids) & set(predicted_kb_ids))

        results.append(
            {
                "id": case_id,
                "text": case["text"],
                "case_type": case.get("case_type"),
                "expected_dept_id": expected_dept_id,
                "acceptable_dept_ids": acceptable_dept_ids,
                "predicted_top1": predicted_top1,
                "predicted_top3": predicted_top3,
                "top1_correct": predicted_top1 in acceptable_dept_ids,
                "top3_contains_expected": bool(set(acceptable_dept_ids) & set(predicted_top3)),
                "expected_kb_ids": expected_kb_ids,
                "predicted_kb_ids": predicted_kb_ids,
                "kb_hit": kb_hit,
                "confidence": prediction.get("confidence"),
                "needs_review": bool(prediction.get("needs_review", False)),
            }
        )
    return results


def _ratio(numerator: int | float, denominator: int | float) -> float:
    if not denominator:
        return 0.0
    return round(float(numerator) / float(denominator), 4)


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    top1_correct = sum(1 for item in results if item["top1_correct"])
    top3_correct = sum(1 for item in results if item["top3_contains_expected"])
    needs_review = sum(1 for item in results if item["needs_review"])
    confidence_values = [
        float(item["confidence"])
        for item in results
        if item.get("confidence") is not None
    ]

    kb_eval_items = [item for item in results if item["kb_hit"] is not None]
    kb_hits = sum(1 for item in kb_eval_items if item["kb_hit"])

    by_expected_dept: dict[str, dict[str, Any]] = {}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in results:
        grouped[item["expected_dept_id"]].append(item)

    for dept_id, items in sorted(grouped.items()):
        count = len(items)
        dept_top1_correct = sum(1 for item in items if item["top1_correct"])
        dept_top3_correct = sum(1 for item in items if item["top3_contains_expected"])
        by_expected_dept[dept_id] = {
            "total": count,
            "top1_correct": dept_top1_correct,
            "top3_correct": dept_top3_correct,
            "top1_accuracy": _ratio(dept_top1_correct, count),
            "top3_recall": _ratio(dept_top3_correct, count),
        }

    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for item in results:
        confusion[item["expected_dept_id"]][item["predicted_top1"] or "-"] += 1

    return {
        "total_cases": total,
        "top1_accuracy": _ratio(top1_correct, total),
        "top3_recall": _ratio(top3_correct, total),
        "kb_eval_cases": len(kb_eval_items),
        "kb_hit_rate": _ratio(kb_hits, len(kb_eval_items)) if kb_eval_items else None,
        "avg_confidence": _avg(confidence_values),
        "needs_review_rate": _ratio(needs_review, total),
        "by_expected_dept": by_expected_dept,
        "confusion_matrix": {expected: dict(predicted) for expected, predicted in confusion.items()},
    }


def run_retrieval_benchmark(cases: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from app.triage import TriageService

    service = TriageService()
    predictions: dict[str, dict[str, Any]] = {}
    for case in cases:
        preview = service.triage_preview(case["text"])
        predictions[str(case["id"])] = {
            "dept_candidates": [
                {"dept_id": dept_id, "score": score}
                for dept_id, score in preview.get("dept_candidates", [])
            ],
            "kb_candidates": preview.get("kb_candidates", []),
            "confidence": preview.get("confidence"),
            "needs_review": preview.get("needs_review", False),
        }

    results = evaluate_predictions(cases, predictions)
    metrics = compute_metrics(results)
    return results, metrics


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _write_cases_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CASE_CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _csv_value(row.get(field)) for field in CASE_CSV_FIELDS})


def _write_confusion_matrix_csv(path: Path, confusion_matrix: dict[str, dict[str, int]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["expected_dept_id", "predicted_dept_id", "count"])
        writer.writeheader()
        for expected, predicted_counts in sorted(confusion_matrix.items()):
            for predicted, count in sorted(predicted_counts.items()):
                writer.writerow(
                    {
                        "expected_dept_id": expected,
                        "predicted_dept_id": predicted,
                        "count": count,
                    }
                )


def _write_retrieval_artifacts(out_dir: Path, results: list[dict[str, Any]], metrics: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    cases_path = out_dir / "cases.jsonl"
    cases_path.write_text("", encoding="utf-8")
    for row in results:
        _append_jsonl(cases_path, row)
    with (out_dir / "cases.csv").open("w", encoding="utf-8-sig", newline="") as f:
        fieldnames = sorted({key for row in results for key in row})
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in results:
            writer.writerow({field: _csv_value(row.get(field)) for field in fieldnames})
    _write_confusion_matrix_csv(out_dir / "confusion_matrix.csv", metrics.get("confusion_matrix", {}))
    (out_dir / "errors.jsonl").write_text("", encoding="utf-8")


def _load_department_names() -> dict[str, str]:
    from app.db import get_session
    from app.models import Department

    session = get_session()
    try:
        return {
            row.dept_id: row.name
            for row in session.query(Department).all()
        }
    finally:
        session.close()


def _create_benchmark_ticket(case: dict[str, Any], run_id: str) -> tuple[str, str]:
    from app.db import get_session
    from app.repositories import add_customer_message, add_operator_message, create_ticket, upsert_identity

    case_id = str(case["id"])
    ingest_payload = case.get("ingest_payload") if isinstance(case.get("ingest_payload"), dict) else {}
    channel = str(ingest_payload.get("channel") or "benchmark")
    integration_id = str(ingest_payload.get("integration_id") or "full_pipeline")
    sender_ref = f"benchmark:{run_id}:{case_id}"
    external_thread_id = f"benchmark-thread:{run_id}:{case_id}"
    messages = _case_messages(case)
    if not messages:
        raise ValueError(f"Case {case_id} has no messages")

    session = get_session()
    try:
        identity = upsert_identity(
            session,
            channel,
            integration_id,
            sender_ref,
            metadata={"benchmark_case_id": case_id, "benchmark_run_id": run_id},
        )
        ticket = create_ticket(session, identity.id, channel, integration_id)
        ticket.subject = f"Benchmark {case_id}"
        ticket.meta = {
            **(ticket.meta or {}),
            "benchmark": True,
            "benchmark_case_id": case_id,
            "benchmark_run_id": run_id,
        }

        message = None
        for index, item in enumerate(messages, start=1):
            author_type = item.get("author_type") or "customer"
            content = item["content"]
            external_message_id = f"benchmark-msg:{run_id}:{case_id}:{index}"
            if author_type == "customer":
                message = add_customer_message(
                    session,
                    ticket.id,
                    identity.id,
                    channel,
                    integration_id,
                    content,
                    external_message_id=external_message_id,
                    external_thread_id=external_thread_id,
                    metadata={"benchmark_case_id": case_id, "benchmark_run_id": run_id},
                )
            else:
                message = add_operator_message(
                    session,
                    ticket.id,
                    operator_id=None,
                    content=content,
                    author_type=author_type,
                    external_message_id=external_message_id,
                    external_thread_id=external_thread_id,
                    metadata={"benchmark_case_id": case_id, "benchmark_run_id": run_id},
                )

        if message is None:
            raise ValueError(f"Case {case_id} did not create a message")
        session.commit()
        return str(ticket.id), str(message.id)
    finally:
        session.close()


def _load_triage_run_snapshot(triage_run_id: str | None) -> dict[str, Any]:
    if not triage_run_id:
        return {}

    from app.db import get_session
    from app.models import TriageRun

    session = get_session()
    try:
        row = session.get(TriageRun, uuid.UUID(str(triage_run_id)))
        if row is None:
            return {}
        return {
            "model": row.model,
            "raw_llm_output": row.raw_llm_output or {},
            "dept_pred_id": row.dept_pred_id,
        }
    finally:
        session.close()


def _extract_dept_ids_from_top3(raw_top3: Any) -> list[str]:
    ids = []
    for item in raw_top3 or []:
        if isinstance(item, dict) and item.get("dept_id"):
            ids.append(str(item["dept_id"]))
        elif isinstance(item, str):
            ids.append(item)
    return ids


def _extract_kb_ids(raw_items: Any) -> list[str]:
    ids = []
    for item in raw_items or []:
        if isinstance(item, dict):
            kb_id = item.get("kb_id") or item.get("id")
        else:
            kb_id = item
        if kb_id:
            ids.append(str(kb_id))
    return ids


def _route_explanation(agent_card: dict[str, Any], raw_llm_output: dict[str, Any]) -> str:
    routing = agent_card.get("routing") if isinstance(agent_card.get("routing"), dict) else {}
    for source in (agent_card, routing, raw_llm_output):
        for key in ("route_explanation", "routing_reason", "reasoning", "explanation"):
            value = source.get(key) if isinstance(source, dict) else None
            if value:
                return str(value).strip()
    return ""


def _base_full_row(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": str(case["id"]),
        "case_type": case.get("case_type"),
        "content": case["text"],
        "expected_dept_id": str(case["expected_dept_id"]),
        "acceptable_dept_ids": _acceptable_dept_ids(case),
        "expected_kb_ids": _as_str_list(case.get("expected_kb_ids")),
        "expected_needs_review": case.get("expected_needs_review"),
        "triage_status": "not_started",
        "error": None,
    }


def _evaluate_full_case(
    *,
    case: dict[str, Any],
    service: Any,
    dept_names: dict[str, str],
    run_id: str,
) -> dict[str, Any]:
    start = time.perf_counter()
    row = _base_full_row(case)
    acceptable = set(row["acceptable_dept_ids"])
    expected_kb_ids = set(row["expected_kb_ids"])

    try:
        preview = service.triage_preview(case["text"])
        rag_top3_dept_ids = [
            dept_id
            for dept_id, _score in (preview.get("dept_candidates") or [])[:3]
        ]
        retrieved_kb_ids = _extract_kb_ids(preview.get("kb_candidates"))

        ticket_id, message_id = _create_benchmark_ticket(case, run_id)
        triage_out = service.triage_and_persist(
            ticket_id=ticket_id,
            message_id=message_id,
            message=None,
        )
        agent_card = triage_out.get("agent_card") or {}
        routing = agent_card.get("routing") if isinstance(agent_card.get("routing"), dict) else {}
        llm_top3_dept_ids = _extract_dept_ids_from_top3(routing.get("top3"))
        llm_selected_dept_id = (
            routing.get("predicted_dept_id")
            or (llm_top3_dept_ids[0] if llm_top3_dept_ids else None)
        )
        if llm_selected_dept_id is not None:
            llm_selected_dept_id = str(llm_selected_dept_id)

        card_kb_refs = agent_card.get("kb_refs") or []
        card_kb_ids = _extract_kb_ids(card_kb_refs)
        all_kb_ids = set(retrieved_kb_ids) | set(card_kb_ids)
        triage_run_id = triage_out.get("triage_run_id")
        run_snapshot = _load_triage_run_snapshot(triage_run_id)
        raw_llm_output = run_snapshot.get("raw_llm_output") or {}
        model = run_snapshot.get("model") or ""
        llm_error = raw_llm_output.get("error") if isinstance(raw_llm_output, dict) else None

        needs_review = bool(routing.get("needs_review", False))
        expected_needs_review = row.get("expected_needs_review")
        confidence = routing.get("confidence")

        row.update(
            {
                "llm_selected_dept_id": llm_selected_dept_id,
                "llm_selected_dept_name": dept_names.get(llm_selected_dept_id or "", ""),
                "llm_top1_correct": bool(llm_selected_dept_id and llm_selected_dept_id in acceptable),
                "llm_top3_dept_ids": llm_top3_dept_ids,
                "rag_top3_dept_ids": rag_top3_dept_ids,
                "rag_top3_contains_expected": bool(acceptable & set(rag_top3_dept_ids)),
                "retrieved_kb_ids": retrieved_kb_ids,
                "card_kb_ids": card_kb_ids,
                "kb_hit": bool(expected_kb_ids & all_kb_ids) if expected_kb_ids else None,
                "confidence": confidence,
                "needs_review": needs_review,
                "needs_review_match": (
                    needs_review == bool(expected_needs_review)
                    if expected_needs_review is not None
                    else None
                ),
                "summary": (agent_card.get("summary") or "").strip(),
                "route_explanation": _route_explanation(agent_card, raw_llm_output),
                "clarifying_questions": list(agent_card.get("questions") or []),
                "draft_reply": (agent_card.get("draft_reply") or "").strip(),
                "kb_refs": card_kb_refs,
                "triage_status": "completed",
                "error": None,
                "llm_error": llm_error,
                "llm_used": bool(model and model != "retrieval-only" and not llm_error),
                "model": model,
                "latency_ms": round((time.perf_counter() - start) * 1000),
                "ticket_id": ticket_id,
                "message_id": message_id,
                "triage_run_id": triage_run_id,
                "raw_agent_card": agent_card,
                "raw_llm_output": raw_llm_output,
            }
        )
        return row
    except Exception as exc:
        row.update(
            {
                "triage_status": "failed",
                "error": str(exc),
                "latency_ms": round((time.perf_counter() - start) * 1000),
                "llm_top1_correct": False,
                "rag_top3_contains_expected": False,
                "kb_hit": None,
                "needs_review": None,
                "needs_review_match": None,
                "llm_used": False,
            }
        )
        return row


def _full_metric_block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    kb_eval_items = [item for item in rows if item.get("kb_hit") is not None]
    confidence_values = [
        float(item["confidence"])
        for item in rows
        if item.get("confidence") is not None
    ]
    latency_values = [
        float(item["latency_ms"])
        for item in rows
        if item.get("latency_ms") is not None
    ]
    needs_review_items = [item for item in rows if item.get("needs_review") is not None]
    needs_review_match_items = [
        item for item in rows if item.get("needs_review_match") is not None
    ]
    return {
        "total_cases": total,
        "llm_top1_accuracy": _ratio(sum(1 for item in rows if item.get("llm_top1_correct")), total),
        "rag_top3_recall": _ratio(sum(1 for item in rows if item.get("rag_top3_contains_expected")), total),
        "kb_eval_cases": len(kb_eval_items),
        "kb_hit_rate": (
            _ratio(sum(1 for item in kb_eval_items if item.get("kb_hit")), len(kb_eval_items))
            if kb_eval_items
            else None
        ),
        "needs_review_rate": (
            _ratio(sum(1 for item in needs_review_items if item.get("needs_review")), len(needs_review_items))
            if needs_review_items
            else None
        ),
        "needs_review_expected_match_rate": (
            _ratio(
                sum(1 for item in needs_review_match_items if item.get("needs_review_match")),
                len(needs_review_match_items),
            )
            if needs_review_match_items
            else None
        ),
        "average_confidence": _avg(confidence_values),
        "average_latency_ms": _avg(latency_values),
    }


def _group_full_metrics(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key) or "-")].append(row)
    return {group_key: _full_metric_block(items) for group_key, items in sorted(grouped.items())}


def _full_confusion_matrix(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        expected = str(row.get("expected_dept_id") or "-")
        predicted = str(row.get("llm_selected_dept_id") or "-")
        confusion[expected][predicted] += 1
    return {expected: dict(predicted) for expected, predicted in confusion.items()}


def _build_full_summary(rows: list[dict[str, Any]], dataset: Path) -> dict[str, Any]:
    completed_rows = [row for row in rows if row.get("triage_status") == "completed"]
    failed_rows = [row for row in rows if row.get("triage_status") == "failed"]
    metric_rows = completed_rows
    summary = {
        "dataset": str(dataset),
        "total_cases": len(rows),
        "completed_cases": len(completed_rows),
        "failed_cases": len(failed_rows),
        "completion_rate": _ratio(len(completed_rows), len(rows)),
        "retrieval_fallback_cases": sum(
            1 for row in completed_rows if row.get("model") == "retrieval-only" or row.get("llm_error")
        ),
        **_full_metric_block(metric_rows),
        "metrics_by_case_type": _group_full_metrics(metric_rows, "case_type"),
        "metrics_by_department": _group_full_metrics(metric_rows, "expected_dept_id"),
        "confusion_matrix": _full_confusion_matrix(metric_rows),
    }
    summary["total_cases"] = len(rows)
    return summary


def run_full_pipeline_benchmark(
    cases: list[dict[str, Any]],
    *,
    dataset: Path,
    out_dir: Path,
    limit: int | None = None,
    sleep_seconds: float = 0.0,
    resume: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cases_path = out_dir / "cases.jsonl"
    errors_path = out_dir / "errors.jsonl"

    if not resume:
        for path in (
            cases_path,
            errors_path,
            out_dir / "cases.csv",
            out_dir / "summary.json",
            out_dir / "confusion_matrix.csv",
        ):
            if path.exists():
                path.unlink()

    existing_rows = _read_jsonl(cases_path) if resume else []
    processed_case_ids = {str(row.get("case_id")) for row in existing_rows}

    selected_cases = cases[:limit] if limit is not None else cases
    pending_cases: list[dict[str, Any]] = []
    for case in selected_cases:
        case_id = str(case["id"])
        if case_id in processed_case_ids:
            print(f"[benchmark] skip {case_id}: already processed", flush=True)
        else:
            pending_cases.append(case)

    run_id = uuid.uuid4().hex[:12]
    all_rows = list(existing_rows)

    if pending_cases:
        from app.triage import TriageService

        service = TriageService()
        dept_names = _load_department_names()
    else:
        service = None
        dept_names = {}

    for index, case in enumerate(pending_cases, start=1):
        case_id = str(case["id"])

        print(f"[benchmark] full_pipeline {index}/{len(pending_cases)} case={case_id}", flush=True)
        row = _evaluate_full_case(
            case=case,
            service=service,
            dept_names=dept_names,
            run_id=run_id,
        )
        _append_jsonl(cases_path, row)
        if row.get("triage_status") == "failed":
            _append_jsonl(errors_path, row)
        all_rows.append(row)

        if sleep_seconds > 0 and index < len(pending_cases):
            time.sleep(sleep_seconds)

    summary = _build_full_summary(all_rows, dataset)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    _write_cases_csv(out_dir / "cases.csv", all_rows)
    _write_confusion_matrix_csv(out_dir / "confusion_matrix.csv", summary.get("confusion_matrix", {}))
    if not errors_path.exists():
        errors_path.write_text("", encoding="utf-8")
    return all_rows, summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run synthetic triage quality benchmark.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument(
        "--mode",
        choices=["retrieval_only", "full_pipeline"],
        default="retrieval_only",
        help="retrieval_only is fast and does not call LLM; full_pipeline creates tickets and calls LLM.",
    )
    parser.add_argument("--output", type=Path, default=None, help="Legacy JSON report/summary path.")
    parser.add_argument("--out", type=Path, default=None, help="Directory for benchmark artifacts.")
    parser.add_argument("--limit", type=int, default=None, help="Process only the first N dataset cases.")
    parser.add_argument("--sleep-seconds", type=float, default=0.0, help="Delay between full_pipeline cases.")
    parser.add_argument("--resume", action="store_true", help="Skip cases already present in cases.jsonl.")
    parser.add_argument("--fail-under-top1", type=float, default=None)
    parser.add_argument("--fail-under-top3", type=float, default=None)
    return parser


def _limited_cases(cases: list[dict[str, Any]], limit: int | None) -> list[dict[str, Any]]:
    if limit is None:
        return cases
    if limit < 0:
        raise ValueError("--limit must be non-negative")
    return cases[:limit]


def main() -> int:
    _ensure_stdout_utf8()
    args = build_arg_parser().parse_args()
    cases = load_dataset(args.dataset)

    if args.mode == "retrieval_only":
        selected_cases = _limited_cases(cases, args.limit)
        results, metrics = run_retrieval_benchmark(selected_cases)
        report = {
            "dataset": str(args.dataset),
            "mode": args.mode,
            "metrics": metrics,
            "results": results,
        }

        rendered = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        print(rendered)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        if args.out:
            _write_retrieval_artifacts(args.out, results, metrics)

        top1_metric = metrics["top1_accuracy"]
        top3_metric = metrics["top3_recall"]
    else:
        out_dir = args.out or DEFAULT_FULL_OUT_DIR
        _rows, metrics = run_full_pipeline_benchmark(
            cases,
            dataset=args.dataset,
            out_dir=out_dir,
            limit=args.limit,
            sleep_seconds=args.sleep_seconds,
            resume=args.resume,
        )
        rendered = json.dumps(metrics, ensure_ascii=False, indent=2, default=str)
        print(rendered)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")

        top1_metric = metrics["llm_top1_accuracy"]
        top3_metric = metrics["rag_top3_recall"]

    if args.fail_under_top1 is not None and top1_metric < args.fail_under_top1:
        return 2
    if args.fail_under_top3 is not None and top3_metric < args.fail_under_top3:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
