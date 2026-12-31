"""接入层：FastAPI 入口（D0 最小闭环 + D1 Agent 编排与轨迹查询）。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel

from app.agent.orchestrator import run_agent
from app.agent.prompts import TOOL_SPECS
from app.rag.pipeline import ask

app = FastAPI(title="体检报告解读助手", version="0.2.0-d2")


class AskRequest(BaseModel):
    question: str
    session_id: str | None = None


class AgentRequest(BaseModel):
    message: str
    session_id: str | None = None
    report: dict | None = None


@app.get("/health")
def health():
    return {"status": "ok", "stage": "D1"}


@app.post("/api/ask")
def api_ask(req: AskRequest):
    """D0 兼容接口：提问-检索-带引用回答。"""
    return ask(req.question, req.session_id)


@app.post("/api/agent/chat")
def api_agent_chat(req: AgentRequest):
    """D1 Agent 接口：四类意图、三级工具编排、护栏与轨迹留痕。"""
    return run_agent(req.message, req.session_id, req.report)


@app.get("/api/agent/tools")
def api_agent_tools():
    """工具清单（入参/出参说明）。"""
    return {"tools": TOOL_SPECS}


@app.get("/api/agent/demo-reports")
def api_agent_demo_reports():
    """内置虚构演示报告（均标注「演示数据」，严禁真实患者信息）。"""
    folder = Path("data/demo_reports")
    if not folder.exists():
        return {"reports": []}
    return {"reports": [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]}


@app.get("/api/agent/trace/{trace_id}")
def api_agent_trace(trace_id: str):
    """按 trace_id 查询链路轨迹（意图、槽位、工具入参出参、检索片段、耗时）。"""
    folder = Path("logs")
    if not folder.exists():
        return {"found": False, "trace_id": trace_id}
    for p in sorted(folder.glob("trace_*.jsonl"), reverse=True):
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("trace_id") == trace_id:
                return {"found": True, "trace": rec}
    return {"found": False, "trace_id": trace_id}
