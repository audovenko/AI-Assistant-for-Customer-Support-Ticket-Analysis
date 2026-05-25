from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Paths:
    base_dir: Path
    departments_json: Path
    kb_json: Path
    cases_json: Path
    index_dir: Path


def default_paths() -> Paths:
    base_dir = Path(__file__).resolve().parent.parent
    return Paths(
        base_dir=base_dir,
        departments_json=base_dir / "departments.json",
        kb_json=base_dir / "kb_expanded_v1.json",
        cases_json=base_dir / "cases_seed_v2_with_kb_refs.json",
        index_dir=Path(os.getenv("INDEX_DIR", str(base_dir / "data" / "indexes"))),
    )


@dataclass(frozen=True)
class RetrievalConfig:
    dept_top_k: int = 8
    cases_top_k: int = 8
    kb_top_k: int = 12
    kb_return_k: int = 5
    strong_case_sim_threshold: float = 0.45
    strong_case_min_count: int = 2
    alpha_dept_profiles_default: float = 0.80
    alpha_dept_profiles_if_cases_strong: float = 0.65
    beta_kb_semantic_default: float = 0.90
    beta_kb_semantic_if_cases_strong: float = 0.75
    needs_review_conf_threshold: float = 0.25


@dataclass(frozen=True)
class LLMConfig:
    model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    temperature: float = float(os.getenv("GEMINI_TEMPERATURE", "0.2"))
    prompt_version: str = "triage_v1"


@dataclass(frozen=True)
class TriageServiceConfig:
    dept_defs_cache_seconds: int = int(os.getenv("TRIAGE_DEPT_DEFS_CACHE_SECONDS", "300"))
    index_signature_cache_seconds: float = float(os.getenv("TRIAGE_INDEX_SIGNATURE_CACHE_SECONDS", "1.0"))


@dataclass(frozen=True)
class AuthConfig:
    jwt_secret: str = os.getenv("JWT_SECRET", "change-me")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))


@dataclass(frozen=True)
class ChunkingConfig:
    chunk_size_chars: int = int(os.getenv("KB_CHUNK_SIZE", "1000"))
    overlap_chars: int = int(os.getenv("KB_CHUNK_OVERLAP", "200"))


@dataclass(frozen=True)
class SbertConfig:
    model_name: str = os.getenv("EMBEDDING_MODEL", "ai-forever/sbert_large_nlu_ru")
    device: str = os.getenv("SBERT_DEVICE", "cpu")
    batch_size: int = int(os.getenv("SBERT_BATCH_SIZE", "16"))
    normalize: bool = True


@dataclass(frozen=True)
class FaissPaths:
    dept_index: str = "dept_profiles_v1.faiss"
    dept_meta: str = "dept_profiles_v1.meta.pkl"
    cases_index: str = "cases_v1.faiss"
    cases_meta: str = "cases_v1.meta.pkl"
    kb_index: str = "kb_chunks_v1.faiss"
    kb_meta: str = "kb_chunks_v1.meta.pkl"


@dataclass(frozen=True)
class EmailConfig:
    delivery_enabled: bool = os.getenv("EMAIL_DELIVERY_ENABLED", "false").lower() in {"1", "true", "yes"}
    delivery_mode: str = os.getenv("EMAIL_DELIVERY_MODE", "smtp")
    smtp_host: str | None = os.getenv("SMTP_HOST")
    smtp_port: int = int(os.getenv("SMTP_PORT", "465"))
    smtp_username: str | None = os.getenv("SMTP_USERNAME")
    smtp_password: str | None = os.getenv("SMTP_PASSWORD")
    smtp_oauth_token: str | None = os.getenv("SMTP_OAUTH_TOKEN")
    smtp_from_email: str = os.getenv("SMTP_FROM_EMAIL", "support-ai@example.local")
    smtp_from_name: str = os.getenv("SMTP_FROM_NAME", "Support AI")
    smtp_timeout_seconds: float = float(os.getenv("SMTP_TIMEOUT_SECONDS", "20"))
    smtp_use_ssl: bool = os.getenv("SMTP_USE_SSL", "true").lower() in {"1", "true", "yes"}
    smtp_use_starttls: bool = os.getenv("SMTP_USE_STARTTLS", "true").lower() in {"1", "true", "yes"}
    dept_email_map: str = os.getenv("DEPT_EMAIL_MAP", "{}")
    dept_email_default: str | None = os.getenv("DEPT_EMAIL_DEFAULT")


@dataclass(frozen=True)
class IndexingConfig:
    auto_rebuild_enabled: bool = os.getenv("INDEX_AUTO_REBUILD_ENABLED", "true").lower() in {"1", "true", "yes"}
    rebuild_interval_minutes: int = int(os.getenv("INDEX_REBUILD_INTERVAL_MINUTES", "30"))
    job_stale_after_minutes: int = int(os.getenv("INDEX_JOB_STALE_AFTER_MINUTES", "30"))
    worker_poll_seconds: int = int(os.getenv("INDEX_WORKER_POLL_SECONDS", "5"))


@dataclass(frozen=True)
class TriageWorkerConfig:
    job_stale_after_minutes: int = int(os.getenv("TRIAGE_JOB_STALE_AFTER_MINUTES", "15"))
    worker_poll_seconds: float = float(os.getenv("TRIAGE_WORKER_POLL_SECONDS", "0.5"))
