from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select

from app.chunking import chunk_text
from app.config import ChunkingConfig, FaissPaths, SbertConfig, default_paths
from app.db import get_session
from app.embeddings import SbertEmbedder
from app.faiss_bundle import FaissBundle, build_flat_ip_index, save_bundle
from app.models import Department, KBArticle, KBChunk, Ticket, TicketMessage, TriageRun, VectorIndexItem
from app.repositories import clear_vector_index
from app.utils import normalize_text, sha256_hex, utcnow


INDEX_MANIFEST = "index_manifest.json"
INDEX_BUILD_LOCK = ".index_rebuild.lock"


def _embedding_dim(embedder: SbertEmbedder) -> int:
    dim = embedder.model.get_sentence_embedding_dimension()
    if dim is None:
        raise RuntimeError("Embedding model did not report vector dimension")
    return int(dim)


def _encode_or_empty(embedder: SbertEmbedder, texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, _embedding_dim(embedder)), dtype=np.float32)
    return embedder.encode(texts)


def _publish_index_files(tmp_dir: Path, target_dir: Path, manifest: dict[str, Any]) -> None:
    fp = FaissPaths()
    filenames = [
        fp.dept_index,
        fp.dept_meta,
        fp.cases_index,
        fp.cases_meta,
        fp.kb_index,
        fp.kb_meta,
    ]

    target_dir.mkdir(parents=True, exist_ok=True)
    for filename in filenames:
        os.replace(tmp_dir / filename, target_dir / filename)

    manifest_tmp = target_dir / f".{INDEX_MANIFEST}.{manifest['build_id']}.tmp"
    manifest_tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(manifest_tmp, target_dir / INDEX_MANIFEST)


def _acquire_build_lock(target_dir: Path) -> tuple[int, Path]:
    lock_path = target_dir / INDEX_BUILD_LOCK
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            stale = time.time() - lock_path.stat().st_mtime > 6 * 60 * 60
        except FileNotFoundError:
            return _acquire_build_lock(target_dir)
        if stale:
            lock_path.unlink(missing_ok=True)
            return _acquire_build_lock(target_dir)
        raise RuntimeError("Index rebuild is already running")

    os.write(fd, f"{os.getpid()} {utcnow().isoformat()}".encode("utf-8"))
    return fd, lock_path


def _release_build_lock(fd: int | None, lock_path: Path | None) -> None:
    if fd is not None:
        os.close(fd)
    if lock_path is not None:
        lock_path.unlink(missing_ok=True)


def build_faiss_indexes_from_db(index_dir: Path | None = None) -> dict[str, Any]:
    paths = default_paths()
    target_dir = index_dir or paths.index_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    fp = FaissPaths()
    build_id = uuid.uuid4().hex
    tmp_dir = target_dir / f".build-{build_id}"
    lock_fd: int | None = None
    lock_path: Path | None = None
    session = None

    try:
        lock_fd, lock_path = _acquire_build_lock(target_dir)
        tmp_dir.mkdir(parents=True, exist_ok=False)

        embedder = SbertEmbedder(SbertConfig())
        session = get_session()

        dept_docs: list[dict[str, Any]] = []
        dept_texts: list[str] = []
        depts = session.execute(select(Department).where(Department.is_active == True)).scalars().all()
        for d in depts:
            profile = "\n".join([
                f"{d.dept_id}: {normalize_text(d.name)}",
                normalize_text(d.short_desc or ""),
                "scope_in: " + normalize_text(d.scope_in or ""),
                "scope_out: " + normalize_text(d.scope_out or ""),
                "keywords: " + ", ".join(d.keywords or []),
                "examples: " + "; ".join((d.example_requests or [])[:4]),
            ])
            dept_docs.append({"dept_id": d.dept_id, "name": d.name, "profile": profile})
            dept_texts.append(profile)

        dept_vecs = _encode_or_empty(embedder, dept_texts)
        dept_bundle = FaissBundle(
            "dept_profiles_v1",
            build_flat_ip_index(dept_vecs),
            dept_docs,
            int(dept_vecs.shape[1]),
            embedder.model_name,
        )
        save_bundle(dept_bundle, tmp_dir / fp.dept_index, tmp_dir / fp.dept_meta)

        chunks_exist = session.execute(select(KBChunk)).scalars().first()
        if not chunks_exist:
            cfg = ChunkingConfig()
            now = utcnow()
            articles = session.execute(select(KBArticle).where(KBArticle.is_active == True)).scalars().all()
            for article in articles:
                for i, chunk in enumerate(chunk_text(article.text, cfg)):
                    session.add(
                        KBChunk(
                            kb_id=article.kb_id,
                            chunk_index=i,
                            chunk_text=chunk,
                            token_count=None,
                            meta={"title": article.title},
                            created_at=now,
                        )
                    )
            session.flush()

        kb_docs: list[dict[str, Any]] = []
        kb_texts: list[str] = []
        rows = session.execute(
            select(KBChunk, KBArticle).join(KBArticle, KBArticle.kb_id == KBChunk.kb_id)
        ).all()
        for chunk, article in rows:
            index_text = "\n".join([
                normalize_text(article.title),
                normalize_text(chunk.chunk_text),
                "tags: " + ", ".join(article.tags or []),
            ])
            kb_docs.append({
                "kb_chunk_id": str(chunk.id),
                "kb_id": article.kb_id,
                "title": article.title,
                "url": article.url or "",
                "tags": article.tags or [],
                "chunk_index": chunk.chunk_index,
                "chunk_text": chunk.chunk_text,
            })
            kb_texts.append(index_text)

        kb_vecs = _encode_or_empty(embedder, kb_texts)
        kb_bundle = FaissBundle(
            "kb_chunks_v1",
            build_flat_ip_index(kb_vecs),
            kb_docs,
            int(kb_vecs.shape[1]),
            embedder.model_name,
        )
        save_bundle(kb_bundle, tmp_dir / fp.kb_index, tmp_dir / fp.kb_meta)

        clear_vector_index(session, "kb_chunks_v1")
        now = utcnow()
        for vector_id, doc in enumerate(kb_docs):
            session.add(
                VectorIndexItem(
                    index_name="kb_chunks_v1",
                    item_type="kb_chunk",
                    kb_chunk_id=uuid.UUID(doc["kb_chunk_id"]),
                    ticket_message_id=None,
                    ticket_id=None,
                    vector_id=vector_id,
                    embedding_model=embedder.model_name,
                    embedding_dim=int(kb_vecs.shape[1]),
                    text_hash=sha256_hex(normalize_text(doc["chunk_text"])),
                    created_at=now,
                )
            )

        case_docs: list[dict[str, Any]] = []
        case_texts: list[str] = []
        tickets = session.execute(
            select(Ticket).where(Ticket.status.in_(["resolved", "closed"]))
        ).scalars().all()
        for ticket in tickets:
            messages = session.execute(
                select(TicketMessage)
                .where(TicketMessage.ticket_id == ticket.id)
                .order_by(TicketMessage.created_at.asc())
            ).scalars().all()
            customer_texts = [m.content for m in messages if m.author_type == "customer"][:2]
            resolution_texts = [m.content for m in messages if m.author_type in ("agent", "operator", "system")][-1:]
            triage_run = session.execute(
                select(TriageRun)
                .where(TriageRun.ticket_id == ticket.id)
                .order_by(TriageRun.triaged_at.desc())
            ).scalars().first()
            case_docs.append({
                "ticket_id": str(ticket.id),
                "dept_final_id": ticket.assigned_dept_id,
                "kb_refs": triage_run.kb_refs if triage_run else [],
                "kb_used": [],
            })
            case_texts.append(
                "CLIENT: "
                + " ".join(customer_texts).strip()
                + "\nRESOLUTION: "
                + " ".join(resolution_texts).strip()
                + f"\nFINAL_DEPT: {ticket.assigned_dept_id or ''}"
            )

        case_vecs = _encode_or_empty(embedder, case_texts)
        case_bundle = FaissBundle(
            "cases_v1",
            build_flat_ip_index(case_vecs),
            case_docs,
            int(case_vecs.shape[1]),
            embedder.model_name,
        )
        save_bundle(case_bundle, tmp_dir / fp.cases_index, tmp_dir / fp.cases_meta)

        clear_vector_index(session, "cases_v1")
        now = utcnow()
        for vector_id, doc in enumerate(case_docs):
            session.add(
                VectorIndexItem(
                    index_name="cases_v1",
                    item_type="ticket",
                    kb_chunk_id=None,
                    ticket_message_id=None,
                    ticket_id=uuid.UUID(doc["ticket_id"]),
                    vector_id=vector_id,
                    embedding_model=embedder.model_name,
                    embedding_dim=int(case_vecs.shape[1]),
                    text_hash=None,
                    created_at=now,
                )
            )

        manifest = {
            "build_id": build_id,
            "built_at": utcnow().isoformat(),
            "embedding_model": embedder.model_name,
            "files": {
                "dept_index": fp.dept_index,
                "dept_meta": fp.dept_meta,
                "cases_index": fp.cases_index,
                "cases_meta": fp.cases_meta,
                "kb_index": fp.kb_index,
                "kb_meta": fp.kb_meta,
            },
            "counts": {
                "departments": len(dept_docs),
                "kb_chunks": len(kb_docs),
                "cases": len(case_docs),
            },
        }

        _publish_index_files(tmp_dir, target_dir, manifest)
        session.commit()

        return {
            "dept_profiles": str(target_dir / fp.dept_index),
            "kb_chunks": str(target_dir / fp.kb_index),
            "cases": str(target_dir / fp.cases_index),
            "manifest": str(target_dir / INDEX_MANIFEST),
            "counts": manifest["counts"],
            "build_id": build_id,
        }
    except Exception:
        if session is not None:
            session.rollback()
        raise
    finally:
        if session is not None:
            session.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)
        _release_build_lock(lock_fd, lock_path)


def build_faiss_indexes() -> dict[str, Any]:
    return build_faiss_indexes_from_db()


if __name__ == "__main__":
    out = build_faiss_indexes_from_db()
    print(out)
