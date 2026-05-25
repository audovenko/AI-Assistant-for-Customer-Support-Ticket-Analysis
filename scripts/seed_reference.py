from __future__ import annotations

from pathlib import Path

from app.config import default_paths
from app.data_loader import load_json_list
from app.db import init_engine, get_session
from app.repositories import upsert_departments, upsert_kb_articles, ensure_operator

def main():
    paths = default_paths()
    init_engine()
    session = get_session()
    try:
        upsert_departments(session, load_json_list(paths.departments_json))
        upsert_kb_articles(session, load_json_list(paths.kb_json))
        # create a default admin for first login
        ensure_operator(session, email="admin@example.com", password="admin123", display_name="Admin", role="admin")
        session.commit()
        print("Seeded reference data and default admin admin@example.com / admin123")
    finally:
        session.close()

if __name__ == "__main__":
    main()
