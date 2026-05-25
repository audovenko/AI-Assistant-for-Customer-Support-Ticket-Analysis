from __future__ import annotations

import uuid
import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.build_indexes import INDEX_MANIFEST
from app.config import FaissPaths, LLMConfig, RetrievalConfig, TriageServiceConfig, default_paths
from app.db import get_session
from app.models import Department, Ticket, TicketMessage
from app.prompts import build_triage_prompt
from app.repositories import build_ticket_context, save_triage_run
from app.retrievers import LoadedIndexes, load_indexes, retrieve_dept_candidates, retrieve_kb_candidates
from app.utils import utcnow


@dataclass
class TriageService:
    retrieval_cfg: RetrievalConfig = RetrievalConfig()
    llm_cfg: LLMConfig = LLMConfig()
    service_cfg: TriageServiceConfig = TriageServiceConfig()

    def __post_init__(self):
        self._index_lock = threading.RLock()
        self._dept_defs_lock = threading.RLock()
        self.indexes: LoadedIndexes | None = None
        self._loaded_index_signature: dict[str, Any] = {}
        self._signature_cache: dict[str, Any] = {}
        self._signature_cache_at = 0.0
        self._dept_defs_cache: dict[str, dict[str, Any]] = {}
        self._dept_defs_cache_at = 0.0
        self._last_reload_at: datetime | None = None
        self._last_reload_error: str | None = None
        self._reload_count = 0
        try:
            self.refresh_indexes(force=True)
        except Exception as exc:
            self._last_reload_error = str(exc)

    def _index_file_stat(self, name: str) -> dict[str, Any]:
        path = default_paths().index_dir / name
        if not path.exists():
            return {"path": str(path), "exists": False}
        stat = path.stat()
        return {
            "path": str(path),
            "exists": True,
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    def _current_index_signature(self, use_cache: bool = True) -> dict[str, Any]:
        now = time.monotonic()
        ttl = self.service_cfg.index_signature_cache_seconds
        if use_cache and ttl > 0 and self._signature_cache and now - self._signature_cache_at < ttl:
            return self._signature_cache

        paths = default_paths()
        manifest_path = paths.index_dir / INDEX_MANIFEST
        if manifest_path.exists():
            stat = manifest_path.stat()
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                manifest = {"error": str(exc)}
            signature = {
                "mode": "manifest",
                "manifest_path": str(manifest_path),
                "manifest_size": stat.st_size,
                "manifest_mtime_ns": stat.st_mtime_ns,
                "manifest": manifest,
            }
            self._signature_cache = signature
            self._signature_cache_at = now
            return signature

        fp = FaissPaths()
        signature = {
            "mode": "files",
            "files": {
                "dept_index": self._index_file_stat(fp.dept_index),
                "dept_meta": self._index_file_stat(fp.dept_meta),
                "cases_index": self._index_file_stat(fp.cases_index),
                "cases_meta": self._index_file_stat(fp.cases_meta),
                "kb_index": self._index_file_stat(fp.kb_index),
                "kb_meta": self._index_file_stat(fp.kb_meta),
            },
        }
        self._signature_cache = signature
        self._signature_cache_at = now
        return signature

    def refresh_indexes(self, force: bool = False) -> bool:
        signature = self._current_index_signature(use_cache=not force)
        if not force and self.indexes is not None and signature == self._loaded_index_signature:
            return False

        with self._index_lock:
            signature = self._current_index_signature(use_cache=not force)
            if not force and self.indexes is not None and signature == self._loaded_index_signature:
                return False
            try:
                current_embedder = self.indexes.embedder if self.indexes is not None else None
                self.indexes = load_indexes(embedder=current_embedder)
            except Exception as exc:
                self._last_reload_error = str(exc)
                if force or self.indexes is None:
                    raise
                return False
            self._loaded_index_signature = signature
            self._last_reload_at = utcnow()
            self._last_reload_error = None
            self._reload_count += 1
            return True

    def index_status(self) -> dict[str, Any]:
        disk_signature = self._current_index_signature(use_cache=False)
        return {
            "loaded": self.indexes is not None,
            "in_memory_matches_disk": self.indexes is not None and self._loaded_index_signature == disk_signature,
            "disk_index_signature": disk_signature,
            "loaded_index_signature": self._loaded_index_signature,
            "last_reload_at": self._last_reload_at,
            "last_reload_error": self._last_reload_error,
            "reload_count": self._reload_count,
        }

    def _get_indexes(self) -> LoadedIndexes:
        self.refresh_indexes()
        if self.indexes is None:
            raise RuntimeError("FAISS indexes are not loaded. Rebuild indexes before running triage.")
        return self.indexes

    def _dept_defs(self) -> dict[str, dict[str, Any]]:
        now = time.monotonic()
        ttl = self.service_cfg.dept_defs_cache_seconds
        if ttl > 0 and self._dept_defs_cache and now - self._dept_defs_cache_at < ttl:
            return self._dept_defs_cache

        with self._dept_defs_lock:
            now = time.monotonic()
            if ttl > 0 and self._dept_defs_cache and now - self._dept_defs_cache_at < ttl:
                return self._dept_defs_cache

            dept_defs = self._load_dept_defs()
            self._dept_defs_cache = dept_defs
            self._dept_defs_cache_at = now
            return dept_defs

    def _load_dept_defs(self) -> dict[str, dict[str, Any]]:
        session = get_session()
        try:
            rows = session.execute(select(Department).where(Department.is_active == True)).scalars().all()
            out = {}
            for d in rows:
                out[d.dept_id] = {
                    "name": d.name,
                    "short_desc": d.short_desc or "",
                    "scope_in": [d.scope_in] if d.scope_in else [],
                    "scope_out": [d.scope_out] if d.scope_out else [],
                    "keywords": d.keywords or [],
                    "example_requests": d.example_requests or [],
                }
            return out
        finally:
            session.close()

    def _build_ticket_context(self, ticket_id: str, recent_limit: int = 8) -> str:
        session = get_session()
        try:
            return build_ticket_context(session, uuid.UUID(str(ticket_id)), recent_limit=recent_limit)
        finally:
            session.close()

    @staticmethod
    def _fallback_top3(dept_candidates: list[tuple[str, float]]) -> list[dict[str, Any]]:
        return [{"dept_id": did, "score": float(score)} for did, score in dept_candidates[:3]]

    def _sanitize_llm_top3(
            self,
            raw_top3: Any,
            dept_candidates: list[tuple[str, float]],
    ) -> list[dict[str, Any]]:
        candidate_ids = {dept_id for dept_id, _ in dept_candidates}
        if not isinstance(raw_top3, list):
            return self._fallback_top3(dept_candidates)

        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw_top3:
            if not isinstance(item, dict):
                continue
            dept_id = item.get("dept_id")
            if not dept_id or dept_id in seen or (candidate_ids and dept_id not in candidate_ids):
                continue
            try:
                score = float(item.get("score", 0.0))
            except (TypeError, ValueError):
                score = 0.0
            cleaned.append({"dept_id": dept_id, "score": score})
            seen.add(dept_id)

        fallback = self._fallback_top3(dept_candidates)
        for item in fallback:
            if item["dept_id"] not in seen:
                cleaned.append(item)
                seen.add(item["dept_id"])

        return cleaned[:3]

    def triage_preview(self, message: str) -> dict[str, Any]:
        indexes = self._get_indexes()
        query_vec = indexes.embedder.encode_one(message)
        dept_pack = retrieve_dept_candidates(indexes, message, self.retrieval_cfg, query_vec=query_vec)
        dept_candidates = dept_pack["dept_candidates"]
        top_dept_id = dept_candidates[0][0] if dept_candidates else None
        kb_candidates = retrieve_kb_candidates(
            indexes,
            message,
            top_dept_id,
            dept_pack.get("cases_hits", []),
            self.retrieval_cfg,
            query_vec=query_vec,
        )
        return {
            "dept_candidates": dept_candidates,
            "confidence": dept_pack["confidence"],
            "raw_confidence": dept_pack.get("raw_confidence"),
            "uncertainty_score": dept_pack.get("uncertainty_score"),
            "uncertainty_reasons": dept_pack.get("uncertainty_reasons", []),
            "needs_review": dept_pack["needs_review"],
            "kb_candidates": kb_candidates,
            "cases_hits": dept_pack.get("cases_hits", [])[:5],
        }

    def triage_and_persist(self, ticket_id: str, message_id: str, message: str | None = None) -> dict[str, Any]:
        indexes = self._get_indexes()
        triage_input = (message or "").strip() or self._build_ticket_context(ticket_id)
        query_vec = indexes.embedder.encode_one(triage_input)
        dept_pack = retrieve_dept_candidates(indexes, triage_input, self.retrieval_cfg, query_vec=query_vec)
        dept_candidates = dept_pack["dept_candidates"]
        top_dept_id = dept_candidates[0][0] if dept_candidates else None
        kb_candidates = retrieve_kb_candidates(
            indexes,
            triage_input,
            top_dept_id,
            dept_pack.get("cases_hits", []),
            self.retrieval_cfg,
            query_vec=query_vec,
        )

        llm_json = None
        raw_llm = None
        model_name = "retrieval-only"

        try:
            from app.gemini_client import complete_chat_with_failover

            prompt = build_triage_prompt(triage_input, dept_candidates, self._dept_defs(), kb_candidates)
            llm_result = complete_chat_with_failover(
                primary_model=self.llm_cfg.model,
                messages=[
                    {"role": "system", "content": "Return only valid JSON. No markdown. No extra text."},
                    {"role": "user", "content": prompt},
                ],
                temperature=self.llm_cfg.temperature,
                require_json=True,
            )
            raw_text = llm_result.raw_text
            m = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
            if m:
                llm_json = json.loads(m.group(0))
                raw_llm = {
                    **llm_json,
                    "_provider": llm_result.provider,
                    "_model": llm_result.model,
                    "_key_label": llm_result.key_label,
                }
                model_name = llm_result.model_label
            else:
                raw_llm = {
                    "raw_text": raw_text,
                    "_provider": llm_result.provider,
                    "_model": llm_result.model,
                    "_key_label": llm_result.key_label,
                }
        except Exception as e:
            raw_llm = {"error": str(e)}

        confidence = float(dept_pack.get("confidence", 0.0))
        needs_review = bool(dept_pack.get("needs_review", False))

        if llm_json:
            routing = llm_json.get("routing") or {}
            top3 = self._sanitize_llm_top3(routing.get("top3"), dept_candidates)
            predicted_dept_id = top3[0]["dept_id"] if top3 else None
            kb_by_id = {k["kb_id"]: k for k in kb_candidates}
            kb_refs = []
            for sel in (llm_json.get("kb_selected") or [])[:5]:
                if not isinstance(sel, dict):
                    continue
                kid = sel.get("kb_id")
                if kid and kid in kb_by_id:
                    kb_refs.append({
                        "kb_id": kid,
                        "title": kb_by_id[kid].get("title", ""),
                        "url": kb_by_id[kid].get("url", ""),
                        "score": float(sel.get("score", kb_by_id[kid].get("score", 0.0))),
                    })
            route_explanation = (
                llm_json.get("route_explanation")
                or llm_json.get("reasoning")
                or routing.get("route_explanation")
                or routing.get("reasoning")
                or ""
            )
            agent_card = {
                "language": llm_json.get("language", "ru"),
                "routing": {
                    "predicted_dept_id": predicted_dept_id,
                    "top3": top3,
                    "confidence": confidence,
                    "needs_review": needs_review,
                },
                "summary": (llm_json.get("summary") or "").strip(),
                "route_explanation": str(route_explanation).strip(),
                "questions": list(llm_json.get("questions") or [])[:5],
                "draft_reply": (llm_json.get("draft_reply") or "").strip(),
                "kb_refs": kb_refs,
            }
        else:
            top3 = self._fallback_top3(dept_candidates)
            predicted_dept_id = top3[0]["dept_id"] if top3 else None
            agent_card = {
                "language": "ru",
                "routing": {
                    "predicted_dept_id": predicted_dept_id,
                    "top3": top3,
                    "confidence": confidence,
                    "needs_review": needs_review,
                },
                "route_explanation": "LLM unavailable; route is based on retrieval fallback.",
                "summary": "Клиент описывает запрос. Требуется уточнение деталей.",
                "questions": ["Уточните, пожалуйста, детали запроса и на каком шаге возникает проблема."],
                "draft_reply": "Здравствуйте! Спасибо за обращение. Уточните, пожалуйста, детали, чтобы мы быстрее помогли.",
                "kb_refs": [
                    {"kb_id": k["kb_id"], "title": k.get("title", ""), "url": k.get("url", ""),
                     "score": k.get("score", 0.0)}
                    for k in kb_candidates[:3]
                ],
            }

        session = get_session()
        try:
            run = save_triage_run(
                session,
                ticket_id=uuid.UUID(str(ticket_id)),
                message_id=uuid.UUID(str(message_id)),
                model=model_name,
                prompt_version=self.llm_cfg.prompt_version,
                llm_output=raw_llm,
                agent_card=agent_card,
                confidence=confidence,
            )
            ticket = session.get(Ticket, uuid.UUID(str(ticket_id)))
            status = ticket.status if ticket else "new"
            session.commit()
            triage_run_id = str(run.id)
        finally:
            session.close()

        return {
            "ticket_id": str(ticket_id),
            "message_id": str(message_id),
            "status": status,
            "triage_run_id": triage_run_id,
            "agent_card": agent_card,
        }
