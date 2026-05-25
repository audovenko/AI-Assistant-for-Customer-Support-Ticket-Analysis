from __future__ import annotations

import pytest

from app.config import RetrievalConfig
from app.retrievers import retrieve_dept_candidates, retrieve_kb_candidates
from tests.fakes import make_fake_loaded_indexes


@pytest.mark.integration
def test_retrieval_merges_department_profiles_cases_and_kb_refs():
    indexes = make_fake_loaded_indexes()
    cfg = RetrievalConfig(
        dept_top_k=3,
        cases_top_k=3,
        kb_top_k=3,
        kb_return_k=3,
        strong_case_sim_threshold=0.45,
        strong_case_min_count=2,
        needs_review_conf_threshold=0.25,
    )

    dept_pack = retrieve_dept_candidates(
        indexes,
        "Payment fails with 3DS card error.",
        cfg,
        query_vec=indexes.embedder.encode_one("Payment fails with 3DS card error."),
    )

    assert dept_pack["dept_candidates"][0][0] == "D02"
    assert dept_pack["needs_review"] is False
    assert dept_pack["cases_strong"] is True
    assert len(dept_pack["cases_hits"]) == 3

    kb_candidates = retrieve_kb_candidates(
        indexes,
        "Payment fails with 3DS card error.",
        "D02",
        dept_pack["cases_hits"],
        cfg,
        query_vec=indexes.embedder.encode_one("Payment fails with 3DS card error."),
    )

    kb_ids = [item["kb_id"] for item in kb_candidates]
    assert kb_ids[0] == "kb_005"
    assert "kb_006" in kb_ids
    assert all("score" in item for item in kb_candidates)
