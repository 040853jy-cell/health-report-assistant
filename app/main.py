"""接入层：FastAPI 入口（D0 最小闭环；D2 接入 Agent 编排与会话管理）。"""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from app.rag.pipeline import ask

app = FastAPI(title="体检报告解读助手", version="0.1.0-d0")


class AskRequest(BaseModel):
    question: str
    session_id: str | None = None


@app.get("/health")
def health():
    return {"status": "ok", "stage": "D0"}


@app.post("/api/ask")
def api_ask(req: AskRequest):
    return ask(req.question, req.session_id)
