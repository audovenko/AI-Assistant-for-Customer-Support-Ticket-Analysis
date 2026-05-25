from __future__ import annotations

from app.build_indexes import build_faiss_indexes_from_db

if __name__ == "__main__":
    out = build_faiss_indexes_from_db()
    print(out)
