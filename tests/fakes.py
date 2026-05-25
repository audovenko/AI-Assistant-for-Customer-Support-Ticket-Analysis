from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from app.config import LLMConfig, RetrievalConfig, TriageServiceConfig
from app.triage import TriageService


class FakeEmbedder:
    model_name = "pytest-fake-embedder"

    def encode_one(self, text: str) -> np.ndarray:
        return np.asarray([[1.0, 0.0, 0.0]], dtype=np.float32)


class FakeSearchBundle:
    def __init__(self, docs: list[dict], hits: list[tuple[int, float]]):
        self.docs = docs
        self.hits = hits

    def search(self, query_vec: np.ndarray, top_k: int) -> list[tuple[int, float]]:
        return self.hits[:top_k]


def make_fake_loaded_indexes() -> SimpleNamespace:
    dept_profiles = FakeSearchBundle(
        docs=[
            {"dept_id": "D01", "name": "Auth"},
            {"dept_id": "D02", "name": "Billing"},
            {"dept_id": "D07", "name": "Technical"},
        ],
        hits=[(1, 0.95), (0, 0.25), (2, 0.10)],
    )
    cases = FakeSearchBundle(
        docs=[
            {
                "ticket_id": "case-1",
                "dept_final_id": "D02",
                "kb_refs": [{"kb_id": "kb_005"}],
                "kb_used": ["kb_006"],
            },
            {
                "ticket_id": "case-2",
                "dept_final_id": "D02",
                "kb_refs": [{"kb_id": "kb_005"}],
                "kb_used": [],
            },
            {
                "ticket_id": "case-3",
                "dept_final_id": "D01",
                "kb_refs": [{"kb_id": "kb_003"}],
                "kb_used": [],
            },
        ],
        hits=[(0, 0.90), (1, 0.82), (2, 0.20)],
    )
    kb_chunks = FakeSearchBundle(
        docs=[
            {
                "kb_id": "kb_005",
                "title": "Payment error codes",
                "url": "https://kb.example/payment-error-codes",
                "chunk_text": "3DS, bank card and payment failure guidance.",
                "tags": ["d02", "payment"],
            },
            {
                "kb_id": "kb_006",
                "title": "Invoice and receipt details",
                "url": "https://kb.example/invoice-receipt",
                "chunk_text": "Invoice, receipt and billing document guidance.",
                "tags": ["d02", "invoice"],
            },
            {
                "kb_id": "kb_003",
                "title": "2FA code troubleshooting",
                "url": "https://kb.example/2fa",
                "chunk_text": "Two-factor authentication code troubleshooting.",
                "tags": ["d01", "2fa"],
            },
        ],
        hits=[(0, 0.93), (1, 0.66), (2, 0.30)],
    )
    return SimpleNamespace(
        embedder=FakeEmbedder(),
        dept_profiles=dept_profiles,
        cases=cases,
        kb_chunks=kb_chunks,
    )


def make_fake_triage_service_with_llm_error(monkeypatch) -> TriageService:
    import app.gemini_client as gemini_client

    def raise_llm_error(**kwargs):
        raise RuntimeError("synthetic llm outage")

    monkeypatch.setattr(gemini_client, "complete_chat_with_failover", raise_llm_error)

    service = TriageService.__new__(TriageService)
    service.retrieval_cfg = RetrievalConfig(
        dept_top_k=3,
        cases_top_k=3,
        kb_top_k=3,
        kb_return_k=3,
        strong_case_sim_threshold=0.45,
        strong_case_min_count=2,
        needs_review_conf_threshold=0.25,
    )
    service.llm_cfg = LLMConfig()
    service.service_cfg = TriageServiceConfig()
    service._get_indexes = make_fake_loaded_indexes
    service._dept_defs = lambda: {
        "D01": {"name": "Auth", "short_desc": "Account access"},
        "D02": {"name": "Billing", "short_desc": "Payments and invoices"},
        "D07": {"name": "Technical", "short_desc": "Technical issues"},
    }
    service._build_ticket_context = lambda ticket_id, recent_limit=8: "Payment fails with 3DS card error."
    return service
