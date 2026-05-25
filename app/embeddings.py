from __future__ import annotations

import numpy as np
from sentence_transformers import SentenceTransformer

from app.config import SbertConfig


class SbertEmbedder:
    def __init__(self, cfg: SbertConfig | None = None):
        self.cfg = cfg or SbertConfig()
        self.model = SentenceTransformer(self.cfg.model_name, device=self.cfg.device)

    @property
    def model_name(self) -> str:
        return self.cfg.model_name

    def encode(self, texts: list[str]) -> np.ndarray:
        vecs = self.model.encode(
            texts,
            batch_size=self.cfg.batch_size,
            normalize_embeddings=self.cfg.normalize,
            show_progress_bar=False,
        )
        return np.asarray(vecs, dtype=np.float32)

    def encode_one(self, text: str) -> np.ndarray:
        return self.encode([text])
