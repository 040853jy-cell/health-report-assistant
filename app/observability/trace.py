"""链路留痕：记录意图、检索片段与相似度、工具调用、模型输出（D0 最小字段，D2 扩展）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

LOG_DIR = Path("logs")


def write_trace(record: dict[str, Any]) -> str:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    trace_id = datetime.now().strftime("%Y%m%d%H%M%S") + "-" + record.get("session_id", "default")[:8]
    payload = {"trace_id": trace_id, "timestamp": datetime.now().isoformat(timespec="seconds"), **record}
    path = LOG_DIR / f"trace_{datetime.now():%Y%m%d}.jsonl"
    with path.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return trace_id
