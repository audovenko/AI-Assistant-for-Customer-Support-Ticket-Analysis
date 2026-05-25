from __future__ import annotations

import argparse
import json

from app.build_indexes import build_faiss_indexes
from app.triage import TriageService

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true", help="Run retrieval-only (no Gemini call).")
    args = parser.parse_args()

    build_faiss_indexes()

    svc = TriageService()
    msg = "Здравствуйте! Оплата не проходит, после подтверждения вижу ошибку 12. Пробовал(а) с двух карт — одинаково."

    out = svc.triage_preview(msg)

    print(json.dumps(out, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
