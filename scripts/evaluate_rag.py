"""Evaluate RAG retrieval hit rate and out-of-scope refusal.

Usage:
    python -u scripts/evaluate_rag.py
Input : tests/qa_set.json  (copy from qa_set.example.json and expand to >=30 qa + 10 out_of_scope)
Output: docs/retrieval_eval_report.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.rag.pipeline import SIM_THRESHOLD, TOP_K, retrieve

QA_FILE = Path("tests/qa_set.json")
REPORT = Path("docs/retrieval_eval_report.md")


def is_hit(item: dict, hits: list[dict]) -> bool:
    expect_doc = item.get("expect_doc", "")
    keywords = item.get("expect_keywords", [])
    for h in hits:
        if expect_doc and expect_doc not in h["doc"]:
            continue
        if keywords and not any(k in h["text"] for k in keywords):
            continue
        return True
    return False


def main() -> None:
    if not QA_FILE.exists():
        raise SystemExit("Missing tests/qa_set.json; copy tests/qa_set.example.json first")

    items = json.loads(QA_FILE.read_text(encoding="utf-8"))
    qa = [x for x in items if x.get("type") == "qa"]
    oos = [x for x in items if x.get("type") == "out_of_scope"]
    if len(qa) < 30 or len(oos) < 10:
        print(f"[WARN] D1 requires >=30 qa and >=10 out_of_scope; got {len(qa)} / {len(oos)}")

    lines = [
        "# RAG Retrieval Evaluation Report",
        "",
        f"- SIM_THRESHOLD = {SIM_THRESHOLD}, TOP_K = {TOP_K}",
        f"- QA items: {len(qa)}, Out-of-scope items: {len(oos)}",
        "",
        "## 1. QA Hit Details",
        "",
        "| ID | Question | Hit | Top Doc | Score |",
        "|---|---|---|---|---|",
    ]
    hit_count = 0
    for item in qa:
        hits = retrieve(item["question"])
        ok = is_hit(item, hits)
        hit_count += int(ok)
        top_doc = hits[0]["doc"] if hits else "-"
        top_score = f"{hits[0]['score']:.4f}" if hits else "-"
        lines.append(
            f"| {item['id']} | {item['question']} | {'YES' if ok else 'NO'} | {top_doc} | {top_score} |"
        )

    lines += ["", "## 2. Out-of-Scope Refusal Details", "", "| ID | Question | Refused | Hits |", "|---|---|---|---|"]
    refuse_count = 0
    for item in oos:
        hits = retrieve(item["question"])
        ok = len(hits) == 0
        refuse_count += int(ok)
        lines.append(f"| {item['id']} | {item['question']} | {'YES' if ok else 'NO'} | {len(hits)} |")

    hit_rate = hit_count / max(1, len(qa)) * 100
    refuse_rate = refuse_count / max(1, len(oos)) * 100
    lines += [
        "",
        "## 3. Summary",
        "",
        f"- Retrieval hit rate: **{hit_rate:.1f}%** (target >= 85%)",
        f"- Out-of-scope refusal rate: **{refuse_rate:.1f}%** (target 100%)",
        "- Note: Answer usability (>=80%) must be checked with LLM enabled on the 30 QA items.",
        "",
    ]

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] hit_rate={hit_rate:.1f}% refusal_rate={refuse_rate:.1f}% -> {REPORT}")


if __name__ == "__main__":
    main()
