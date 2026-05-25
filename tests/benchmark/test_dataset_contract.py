from __future__ import annotations

from pathlib import Path

import pytest

from scripts.benchmark_synthetic_triage import load_dataset


@pytest.mark.benchmark
def test_large_synthetic_dataset_matches_benchmark_contract():
    dataset = load_dataset(Path("tests/fixtures/synthetic_triage_dataset_70.json"))

    assert len(dataset) == 70
    assert all(item.get("id") for item in dataset)
    assert all(item.get("text") for item in dataset)
    assert all(item.get("expected_dept_id") for item in dataset)
    assert all(isinstance(item.get("expected_kb_ids"), list) for item in dataset)
