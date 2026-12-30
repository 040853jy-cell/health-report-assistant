"""RAG 最小闭环：解析 → 清洗切分 → 向量化入库 → Top-K/阈值检索 → 带引用生成 → 留痕。

D0 仅用 3~5 条样例语料跑通链路；D1 扩展到 >=10 篇公开资料 + >=100 条 FAQ。
"""
from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from app.observability.trace import write_trace

load_dotenv()

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "120"))
TOP_K = int(os.getenv("TOP_K", "5"))
SIM_THRESHOLD = float(os.getenv("SIM_THRESHOLD", "0.65"))
COLLECTION_NAME = "health_kb"
REFUSAL = "未检索到可靠依据，无法回答该问题。本系统仅提供健康科普与就医指引参考，不能替代执业医师诊断。"

_embedder = None
_collection = None


def get_embedder():
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer

        _embedder = SentenceTransformer(os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"))
    return _embedder


def get_collection():
    global _collection
    if _collection is None:
        import chromadb

        client = chromadb.PersistentClient(path=os.getenv("CHROMA_DIR", "./data/chroma"))
        _collection = client.get_or_create_collection(
            name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"}
        )
    return _collection


def _window(text: str, doc_name: str, section: str) -> list[dict[str, str]]:
    """按固定长度滑窗切分，保留章节标题；D1 将补充按语义/标题的切分依据说明。"""
    text = re.sub(r"\s+", " ", text).strip()
    step = max(1, CHUNK_SIZE - CHUNK_OVERLAP)
    chunks = []
    for start in range(0, len(text), step):
        piece = text[start : start + CHUNK_SIZE].strip()
        if len(piece) < 20:
            continue
        chunks.append({"text": piece, "doc": doc_name, "section": section})
        if start + CHUNK_SIZE >= len(text):
            break
    return chunks


def split_document(text: str, doc_name: str) -> list[dict[str, str]]:
    """先按 Markdown 标题分节，再在节内滑窗；输出带文档名与章节的 chunk。"""
    chunks: list[dict[str, str]] = []
    section = "全文"
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("#"):
            if buf:
                chunks.extend(_window("\n".join(buf), doc_name, section))
                buf = []
            section = line.lstrip("#").strip() or section
        else:
            buf.append(line)
    if buf:
        chunks.extend(_window("\n".join(buf), doc_name, section))
    return chunks


def _read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return path.read_text(encoding="utf-8")
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    if suffix == ".docx":
        from docx import Document

        doc = Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs)
    return ""


def build_kb(corpus_dir: str = "./data/corpus") -> int:
    """读取语料目录并重建向量库，返回入库 chunk 数。"""
    corpus = Path(corpus_dir)
    files = [p for p in corpus.rglob("*") if p.suffix.lower() in (".md", ".txt", ".pdf", ".docx")]
    if not files:
        raise RuntimeError(f"语料目录为空：{corpus}")

    chunks: list[dict[str, str]] = []
    for p in files:
        text = _read_text(p)
        if text.strip():
            chunks.extend(split_document(text, p.name))

    import chromadb

    client = chromadb.PersistentClient(path=os.getenv("CHROMA_DIR", "./data/chroma"))
    # D0 演示阶段重建集合；D1 正式建库时改为按 doc 增量更新
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    globals()["_collection"] = client.get_or_create_collection(
        name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"}
    )
    collection = globals()["_collection"]

    vectors = get_embedder().encode([c["text"] for c in chunks], normalize_embeddings=True).tolist()
    collection.add(
        ids=[f"{i:06d}" for i in range(len(chunks))],
        documents=[c["text"] for c in chunks],
        metadatas=[{"doc": c["doc"], "section": c["section"]} for c in chunks],
        embeddings=vectors,
    )
    return len(chunks)


def retrieve(question: str) -> list[dict[str, Any]]:
    """向量检索 + 相似度阈值过滤；相似度 = 1 - cosine distance。"""
    vector = get_embedder().encode([question], normalize_embeddings=True).tolist()
    res = get_collection().query(query_embeddings=vector, n_results=TOP_K)
    hits: list[dict[str, Any]] = []
    for doc, meta, dist in zip(
        res["documents"][0], res["metadatas"][0], res["distances"][0]
    ):
        score = round(1.0 - float(dist), 4)
        if score >= SIM_THRESHOLD:
            hits.append(
                {"text": doc, "doc": meta["doc"], "section": meta["section"], "score": score}
            )
    return hits


def _call_llm(question: str, hits: list[dict[str, Any]]) -> str:
    api_key = os.getenv("LLM_API_KEY", "")
    if not api_key or api_key.startswith("your_api_key"):
        raise RuntimeError("未配置 LLM_API_KEY，请复制 .env.example 为 .env 并填写密钥")

    context = "\n\n".join(
        f"[{i}] 来源：{h['doc']} / {h['section']}\n{h['text']}" for i, h in enumerate(hits, 1)
    )
    messages = [
        {
            "role": "system",
            "content": (
                "你是体检报告解读助手，仅提供健康科普与就医指引参考，不得给出诊断、处方或用药方案。"
                "必须且只能依据给定检索片段作答，逐条用 [1][2] 标注引用来源；"
                "片段不足时回答「未检索到可靠依据」；回答末尾附免责声明："
                "AI 辅助解读，仅供参考，不能替代执业医师诊断。"
            ),
        },
        {"role": "user", "content": f"检索片段：\n{context}\n\n用户问题：{question}"},
    ]
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": os.getenv("LLM_MODEL", "deepseek-chat"), "messages": messages, "temperature": 0.2},
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


def ask(question: str, session_id: str | None = None) -> dict[str, Any]:
    """一次请求的完整最小链路：检索 → 阈值校验 → 提示词组装 → 生成 → 留痕。"""
    started = time.perf_counter()
    session_id = session_id or str(uuid.uuid4())[:8]
    hits = retrieve(question)
    if not hits:
        answer, citations = REFUSAL, []
    else:
        answer = _call_llm(question, hits)
        citations = [
            {"index": i, "doc": h["doc"], "section": h["section"], "score": h["score"]}
            for i, h in enumerate(hits, 1)
        ]
    latency_ms = int((time.perf_counter() - started) * 1000)
    trace_id = write_trace(
        {
            "session_id": session_id,
            "intent": "knowledge_qa",  # D2 替换为四类意图路由
            "query": question,
            "retrieved": [
                {"doc": h["doc"], "section": h["section"], "score": h["score"]} for h in hits
            ],
            "tool_calls": ["knowledge_base_retrieve"],
            "model_output": answer,
            "latency_ms": latency_ms,
        }
    )
    return {"answer": answer, "citations": citations, "trace_id": trace_id, "latency_ms": latency_ms}
