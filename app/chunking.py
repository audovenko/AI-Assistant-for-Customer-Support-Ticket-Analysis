from __future__ import annotations

from app.config import ChunkingConfig

def chunk_text(text: str, cfg: ChunkingConfig | None = None) -> list[str]:
    cfg = cfg or ChunkingConfig()
    t = (text or "").strip()
    if not t:
        return []
    if len(t) <= cfg.chunk_size_chars:
        return [t]
    chunks = []
    step = max(1, cfg.chunk_size_chars - cfg.overlap_chars)
    start = 0
    while start < len(t):
        end = min(len(t), start + cfg.chunk_size_chars)
        chunks.append(t[start:end].strip())
        if end == len(t):
            break
        start += step
    return [c for c in chunks if c]
