from __future__ import annotations

import pytest

from scripts.benchmark_synthetic_triage import compute_metrics, evaluate_predictions


@pytest.mark.benchmark
def test_synthetic_benchmark_metrics_are_computed_from_predictions():
    cases = [
        {
            "id": "auth",
            "text": "Password reset email does not arrive.",
            "expected_dept_id": "D01",
            "expected_kb_ids": ["kb_001"],
        },
        {
            "id": "billing",
            "text": "Payment failed with 3DS error.",
            "expected_dept_id": "D02",
            "expected_kb_ids": ["kb_005"],
        },
    ]
    predictions = {
        "auth": {
            "dept_candidates": [{"dept_id": "D01", "score": 0.91}, {"dept_id": "D02", "score": 0.30}],
            "kb_candidates": [{"kb_id": "kb_001", "score": 0.88}],
            "confidence": 0.61,
            "needs_review": False,
        },
        "billing": {
            "dept_candidates": [{"dept_id": "D04", "score": 0.70}, {"dept_id": "D02", "score": 0.55}],
            "kb_candidates": [{"kb_id": "kb_009", "score": 0.77}],
            "confidence": 0.15,
            "needs_review": True,
        },
    }

    results = evaluate_predictions(cases, predictions)
    metrics = compute_metrics(results)

    assert metrics["total_cases"] == 2
    assert metrics["top1_accuracy"] == 0.5
    assert metrics["top3_recall"] == 1.0
    assert metrics["kb_hit_rate"] == 0.5
    assert metrics["needs_review_rate"] == 0.5
    assert metrics["by_expected_dept"]["D01"]["top1_accuracy"] == 1.0
    assert metrics["by_expected_dept"]["D02"]["top1_accuracy"] == 0.0
