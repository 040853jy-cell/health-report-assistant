"""Compare pure vector retrieval vs hybrid (vector + keyword) retrieval.

Usage:
    python -u scripts/compare_retrieval.py
Input : tests/qa_set.json
Output: docs/hybrid_retrieval_comparison.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.rag.pipeline import SIM_THRESHOLD, TOP_K, get_collection, get_embedder

QA_FILE = Path("tests/qa_set.json")
REPORT = Path("docs/hybrid_retrieval_comparison.md")


def bigrams(text: str) -> set[str]:
    clean = "".join(ch for ch in text if "\u4e00" <= ch <= "\u9fff" or ch.isalnum())
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def keyword_score(query: str, text: str) -> float:
    qb = bigrams(query)
    if not qb:
        return 0.0
    return len(qb & bigrams(text)) / len(qb)


def hybrid_retrieve(query: str) -> list[dict]:
    n = max(TOP_K * 3, 15)
    vec = get_embedder().encode([query], normalize_embeddings=True).tolist()
    res = get_collection().query(query_embeddings=vec, n_results=n)
    scored = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        v_score = 1.0 - float(dist)
        k_score = keyword_score(query, doc)
        scored.append(
            {
                "text": doc,
                "doc": meta["doc"],
                "section": meta["section"],
                "vector_score": v_score,
                "keyword_score": k_score,
                "hybrid_score": 0.7 * v_score + 0.3 * k_score,
            }
        )
    return sorted(scored, key=lambda x: x["hybrid_score"], reverse=True)[:TOP_K]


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
    qa = [x for x in json.loads(QA_FILE.read_text(encoding="utf-8")) if x.get("type") == "qa"]

    lines = [
        "# Hybrid Retrieval Comparison",
        "",
        f"- SIM_THRESHOLD = {SIM_THRESHOLD}, TOP_K = {TOP_K}",
        "- Hybrid formula: 0.7 * cosine_similarity + 0.3 * bigram_keyword_overlap",
        "",
        "| ID | Question | Vector Top-K | Hybrid Top-K |",
        "|---|---|---|---|",
    ]
    v_hits = h_hits = 0
    for item in qa:
        vec = get_collection().query(
            query_embeddings=get_embedder().encode([item["question"]], normalize_embeddings=True).tolist(),
            n_results=TOP_K,
        )
        vec_hits = [
            {"text": d, "doc": m["doc"], "section": m["section"], "score": 1.0 - float(dist)}
            for d, m, dist in zip(vec["documents"][0], vec["metadatas"][0], vec["distances"][0])
            if 1.0 - float(dist) >= SIM_THRESHOLD
        ]
        hyb = hybrid_retrieve(item["question"])
        v_ok, h_ok = is_hit(item, vec_hits), is_hit(item, hyb)
        v_hits += int(v_ok)
        h_hits += int(h_ok)
        lines.append(f"| {item['id']} | {item['question']} | {'YES' if v_ok else 'NO'} | {'YES' if h_ok else 'NO'} |")

    n = max(1, len(qa))
    lines += [
        "",
        "## Summary",
        "",
        f"- Pure vector hit rate: {v_hits / n * 100:.1f}%",
        f"- Hybrid hit rate: {h_hits / n * 100:.1f}%",
        "",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] vector={v_hits / n * 100:.1f}% hybrid={h_hits / n * 100:.1f}% -> {REPORT}")


if __name__ == "__main__":
    main()
