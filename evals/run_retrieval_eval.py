"""Score keyword, vector, hybrid, and rerank search against practice alerts."""

import json
import sys
from pathlib import Path

# This file is in evals/, so the project root is the parent folder.
# Put that folder on the import path so `backend` imports from any working directory.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.app.retrieval.search import Searcher

KNOWLEDGE_DIR = ROOT / "knowledge"
ALERTS_PATH = Path(__file__).resolve().parent / "test_alerts.json"


def main():
    alerts = json.loads(ALERTS_PATH.read_text(encoding="utf-8"))

    missing = False
    for alert in alerts:
        doc_path = KNOWLEDGE_DIR / alert["correct_doc"]
        if not doc_path.is_file():
            print(alert["id"], alert["correct_doc"])
            missing = True
    if missing:
        sys.exit(1)

    searcher = Searcher(KNOWLEDGE_DIR)
    total = len(alerts)
    failures = {"hybrid": [], "rerank": []}

    for mode in ("keyword", "vector", "hybrid", "rerank"):
        top1 = 0
        top3 = 0
        for alert in alerts:
            results = searcher.search(alert["alert"], mode=mode, top_k=3)
            sources = [item["source"] for item in results]
            correct = alert["correct_doc"]
            if sources and sources[0] == correct:
                top1 += 1
            if correct in sources:
                top3 += 1
            elif mode in failures:
                failures[mode].append(alert["id"])
        print(f"{mode}  top-1: {top1}/{total}   top-3: {top3}/{total}")

    for mode in ("hybrid", "rerank"):
        if failures[mode]:
            print(f"failed top-3 ({mode}):", ", ".join(failures[mode]))
        else:
            print(f"failed top-3 ({mode}): none")


if __name__ == "__main__":
    main()
