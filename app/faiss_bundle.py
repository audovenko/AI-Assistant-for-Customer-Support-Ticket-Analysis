from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import faiss
import numpy as np
import pickle


@dataclass
class FaissBundle:
    name: str
    index: faiss.Index
    docs: list[dict[str, Any]]
    dim: int
    embedding_model: str

    def search(self, query_vec: np.ndarray, top_k: int) -> list[tuple[int, float]]:
        scores, ids = self.index.search(query_vec, top_k)
        out = []
        for i, s in zip(ids[0].tolist(), scores[0].tolist()):
            if i == -1:
                continue
            out.append((int(i), float(s)))
        return out


def build_flat_ip_index(vectors: np.ndarray) -> faiss.Index:
    d = int(vectors.shape[1])
    index = faiss.IndexFlatIP(d)
    index.add(vectors)
    return index


def save_bundle(bundle: FaissBundle, index_path: Path, meta_path: Path) -> None:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(bundle.index, str(index_path))
    with meta_path.open("wb") as f:
        pickle.dump(
            {"name": bundle.name, "docs": bundle.docs, "dim": bundle.dim, "embedding_model": bundle.embedding_model}, f)


def load_bundle(index_path: Path, meta_path: Path) -> FaissBundle:
    idx = faiss.read_index(str(index_path))
    with meta_path.open("rb") as f:
        meta = pickle.load(f)
    return FaissBundle(name=meta["name"], index=idx, docs=meta["docs"], dim=int(meta["dim"]),
                       embedding_model=str(meta["embedding_model"]))
