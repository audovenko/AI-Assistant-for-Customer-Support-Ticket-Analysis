from __future__ import annotations

from sqlalchemy import select

from app.chunking import chunk_text
from app.config import ChunkingConfig
from app.db import init_engine, get_session
from app.models import KBArticle
from app.repositories import replace_kb_chunks

def main():
    init_engine()
    session = get_session()
    try:
        cfg = ChunkingConfig()
        articles = session.execute(select(KBArticle).where(KBArticle.is_active == True)).scalars().all()
        items = []
        for a in articles:
            for i, ch in enumerate(chunk_text(a.text, cfg)):
                items.append({"kb_id": a.kb_id, "chunk_index": i, "chunk_text": ch, "metadata": {"title": a.title}})
        replace_kb_chunks(session, items)
        session.commit()
        print(f"Rebuilt kb_chunks: {len(items)}")
    finally:
        session.close()

if __name__ == "__main__":
    main()
