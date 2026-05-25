from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.config import default_paths, FaissPaths, RetrievalConfig, SbertConfig
from app.embeddings import SbertEmbedder
from app.faiss_bundle import load_bundle, FaissBundle


@dataclass(frozen=True)
class LoadedIndexes:
    embedder: SbertEmbedder
    dept_profiles: FaissBundle
    cases: FaissBundle
    kb_chunks: FaissBundle


def _minmax_norm(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}

    if len(scores) == 1:
        k = next(iter(scores))
        return {k: 1.0}

    vals = list(scores.values())
    mn, mx = min(vals), max(vals)

    if mx - mn < 1e-12:
        return {k: 1.0 for k in scores}

    return {k: (v - mn) / (mx - mn) for k, v in scores.items()}


def load_indexes(embedder: SbertEmbedder | None = None) -> LoadedIndexes:
    paths = default_paths()
    fp = FaissPaths()
    idx_dir = paths.index_dir
    dept_profiles = load_bundle(idx_dir / fp.dept_index, idx_dir / fp.dept_meta)
    cases = load_bundle(idx_dir / fp.cases_index, idx_dir / fp.cases_meta)
    kb_chunks = load_bundle(idx_dir / fp.kb_index, idx_dir / fp.kb_meta)

    embedding_models = {dept_profiles.embedding_model, cases.embedding_model, kb_chunks.embedding_model}
    if len(embedding_models) != 1:
        raise RuntimeError(f"FAISS bundles were built with different embedding models: {sorted(embedding_models)}")

    embedding_model = next(iter(embedding_models))
    if embedder is None or embedder.model_name != embedding_model:
        embedder = SbertEmbedder(SbertConfig(model_name=embedding_model))

    return LoadedIndexes(
        embedder=embedder,
        dept_profiles=dept_profiles,
        cases=cases,
        kb_chunks=kb_chunks,
    )


def retrieve_dept_candidates(
        indexes: LoadedIndexes,
        message: str,
        cfg: RetrievalConfig,
        query_vec: np.ndarray | None = None,
) -> dict[str, Any]:
    q = query_vec if query_vec is not None else indexes.embedder.encode_one(message)

    prof_hits = indexes.dept_profiles.search(q, cfg.dept_top_k)
    prof_scores: dict[str, float] = {}
    for idx, score in prof_hits:
        dept_id = indexes.dept_profiles.docs[idx]["dept_id"]
        prof_scores[dept_id] = max(prof_scores.get(dept_id, 0.0), float(score))

    case_hits = indexes.cases.search(q, cfg.cases_top_k)
    strong_cases = [(i, s) for i, s in case_hits if s >= cfg.strong_case_sim_threshold]

    case_vote: dict[str, float] = {}
    for idx, sim in strong_cases:
        dept_final = indexes.cases.docs[idx].get("dept_final_id")
        if dept_final:
            case_vote[dept_final] = case_vote.get(dept_final, 0.0) + float(sim)

    alpha = (
        cfg.alpha_dept_profiles_if_cases_strong
        if len(strong_cases) >= cfg.strong_case_min_count
        else cfg.alpha_dept_profiles_default
    )

    prof_n = _minmax_norm(prof_scores)
    vote_n = _minmax_norm(case_vote)

    all_depts = set(prof_n) | set(vote_n)
    merged = [
        (d, alpha * prof_n.get(d, 0.0) + (1 - alpha) * vote_n.get(d, 0.0))
        for d in all_depts
    ]
    merged.sort(key=lambda x: x[1], reverse=True)

    top = merged[:max(3, cfg.dept_top_k)]

    conf = 0.0
    if len(top) >= 2:
        top1 = float(top[0][1])
        top2 = float(top[1][1])
        conf = max(0.0, min(1.0, top1 - top2))
    elif len(top) == 1:
        conf = 1.0

    return {
        "dept_candidates": top,
        "confidence": conf,
        "needs_review": conf < cfg.needs_review_conf_threshold,
        "cases_hits": [
            {
                "ticket_id": indexes.cases.docs[i]["ticket_id"],
                "sim": float(s),
                "dept_final_id": indexes.cases.docs[i].get("dept_final_id"),
                "kb_refs": indexes.cases.docs[i].get("kb_refs", []),
                "kb_used": indexes.cases.docs[i].get("kb_used", []),
            }
            for i, s in case_hits
        ],
        "strong_cases_hits": [
            {
                "ticket_id": indexes.cases.docs[i]["ticket_id"],
                "sim": float(s),
                "dept_final_id": indexes.cases.docs[i].get("dept_final_id"),
            }
            for i, s in strong_cases
        ],
        "alpha_profiles": alpha,
        "cases_strong": len(strong_cases) >= cfg.strong_case_min_count,
    }


def retrieve_kb_candidates(
        indexes: LoadedIndexes,
        message_or_summary: str,
        dept_id: str | None,
        case_hits: list[dict[str, Any]],
        cfg: RetrievalConfig,
        query_vec: np.ndarray | None = None,
) -> list[dict[str, Any]]:
    q = query_vec if query_vec is not None else indexes.embedder.encode_one(message_or_summary)
    kb_hits = indexes.kb_chunks.search(q, cfg.kb_top_k)

    semantic_scores: dict[str, float] = {}
    best_snippet: dict[str, str] = {}
    kb_title: dict[str, str] = {}
    kb_url: dict[str, str] = {}
    kb_tags: dict[str, list] = {}

    for idx, score in kb_hits:
        d = indexes.kb_chunks.docs[idx]
        kid = d["kb_id"]
        if score > semantic_scores.get(kid, -1e9):
            semantic_scores[kid] = float(score)
            best_snippet[kid] = (d.get("chunk_text", "") or "")[:260].strip()
            kb_title[kid] = d.get("title", "")
            kb_url[kid] = d.get("url", "")
            kb_tags[kid] = d.get("tags", []) or []

    strong_cases = [
        h for h in case_hits
        if float(h.get("sim", 0.0)) >= cfg.strong_case_sim_threshold
    ]

    case_kb_scores: dict[str, float] = {}
    for h in strong_cases:
        sim = float(h.get("sim", 0.0))
        for ref in (h.get("kb_refs") or []):
            if not isinstance(ref, dict):
                continue
            kb_id = ref.get("kb_id") or ref.get("id")
            if kb_id:
                case_kb_scores[kb_id] = case_kb_scores.get(kb_id, 0.0) + sim
        for kb_id in (h.get("kb_used") or []):
            if kb_id:
                case_kb_scores[kb_id] = case_kb_scores.get(kb_id, 0.0) + sim * 0.8

    beta = (
        cfg.beta_kb_semantic_if_cases_strong
        if len(strong_cases) >= cfg.strong_case_min_count
        else cfg.beta_kb_semantic_default
    )

    sem_n = _minmax_norm(semantic_scores)
    cb_n = _minmax_norm(case_kb_scores)

    all_kb = set(sem_n) | set(cb_n)
    merged = []
    for kid in all_kb:
        score = beta * sem_n.get(kid, 0.0) + (1 - beta) * cb_n.get(kid, 0.0)
        merged.append((kid, float(score)))

    merged.sort(key=lambda x: x[1], reverse=True)

    out = []
    for kid, score in merged[:cfg.kb_return_k]:
        out.append({
            "kb_id": kid,
            "title": kb_title.get(kid, ""),
            "url": kb_url.get(kid, ""),
            "snippet": best_snippet.get(kid, ""),
            "score": score,
        })
    return out
