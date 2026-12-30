"""建库脚本：python scripts/build_kb.py"""
from __future__ import annotations

from app.rag.pipeline import build_kb

if __name__ == "__main__":
    count = build_kb()
    print(f"[OK] 知识库重建完成，共入库 {count} 个 chunk")
