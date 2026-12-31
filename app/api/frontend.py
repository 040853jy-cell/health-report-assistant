"""前端五大模块轻量接口：本地 JSON 持久化，演示级登录与档案，严格脱敏。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.agent.orchestrator import run_agent
from app.agent.tools import (
    RULES,
    classify_abnormal_items,
    knowledge_base_retrieve,
    recommend_department_and_followup,
)
from app.guardrails.policy import check_output, mask_pii, rules_summary

router = APIRouter(prefix="/api/frontend", tags=["frontend"])
STORE = Path("data/store")


def _load(name: str, default: Any) -> Any:
    p = STORE / f"{name}.json"
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def _save(name: str, data: Any) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    (STORE / f"{name}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class AuthReq(BaseModel):
    action: str = "login"
    name: str
    phone: str


class FamilyReq(BaseModel):
    token: str
    name: str
    relation: str
    age: int | None = None


class ReportReq(BaseModel):
    name: str = "演示体检报告"
    age: int | None = None
    gender: str | None = None
    indicators: list[dict[str, Any]] = []
    is_demo: bool = True


class ShareReq(BaseModel):
    report_id: str
    ttl_days: int = 7


class FavoriteReq(BaseModel):
    title: str
    source: str
    note: str = ""


class ChatReq(BaseModel):
    message: str
    session_id: str | None = None
    report: dict | None = None


def _authed_user(token: str) -> dict[str, Any] | None:
    users = _load("users", [])
    return next((u for u in users if u.get("token") == token), None)


@router.post("/auth")
def auth(req: AuthReq):
    """演示级注册/登录：手机号脱敏存储，不收集真实身份信息。"""
    users = _load("users", [])
    name = (req.name or "演示用户").strip()[:20]
    token = uuid.uuid4().hex[:12]
    if req.action == "register" or not users:
        user = {
            "id": uuid.uuid4().hex[:8], "name": name,
            "phone_masked": mask_pii(req.phone or ""), "token": token,
            "family": [],
        }
        users = [u for u in users if u["name"] != name]
        users.append(user)
        _save("users", users)
    else:
        user = next((u for u in users if u["name"] == name), None)
        if not user:
            user = {"id": uuid.uuid4().hex[:8], "name": name,
                    "phone_masked": mask_pii(req.phone or ""), "token": token, "family": []}
            users.append(user)
        user["token"] = token
        _save("users", users)
    return {"user": {k: v for k, v in user.items() if k != "token"}, "token": token}


@router.get("/profile")
def profile(token: str = ""):
    user = _authed_user(token)
    if not user:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": {k: v for k, v in user.items() if k != "token"}}


@router.post("/family")
def add_family(req: FamilyReq):
    users = _load("users", [])
    user = _authed_user(req.token)
    if not user:
        return {"ok": False, "error": "请先登录"}
    user.setdefault("family", []).append(
        {"name": req.name[:20], "relation": req.relation[:10], "age": req.age}
    )
    _save("users", users)
    return {"ok": True, "family": user["family"]}


@router.get("/reports")
def list_reports():
    return {"reports": _load("reports", [])}


@router.api_route("/reports/demo", methods=["GET", "POST"])
def load_demo_reports():
    """把内置虚构演示报告载入本地档案库（均标注「演示数据」）。"""
    folder = Path("data/demo_reports")
    reports = _load("reports", [])
    existing = {r["id"] for r in reports}
    for p in sorted(folder.glob("*.json")):
        raw = json.loads(p.read_text(encoding="utf-8"))
        rid = raw.get("report_id") or f"DEMO-{p.stem}"
        if rid in existing:
            continue
        raw["id"] = rid
        raw["is_demo"] = True
        raw["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        reports.append(raw)
        existing.add(rid)
    _save("reports", reports)
    return {"reports": reports}


@router.post("/reports")
def create_report(req: ReportReq):
    reports = _load("reports", [])
    rid = f"R{uuid.uuid4().hex[:8].upper()}"
    item = {
        "id": rid, "name": req.name, "age": req.age, "gender": req.gender,
        "indicators": req.indicators, "is_demo": req.is_demo,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    reports.append(item)
    _save("reports", reports)
    return {"report": item}


@router.put("/reports/{report_id}")
def update_report(report_id: str, req: ReportReq):
    """人工校对结构化清单。"""
    reports = _load("reports", [])
    for r in reports:
        if r["id"] == report_id:
            r["name"] = req.name
            r["age"] = req.age
            r["gender"] = req.gender
            r["indicators"] = req.indicators
            _save("reports", reports)
            return {"report": r}
    return {"error": "报告不存在"}


def _four_segments(item: dict[str, Any]) -> list[dict[str, str]]:
    """四段式解释卡片：是什么/参考区间 → 本次结果 → 偏离说明 → 就医与复查建议。"""
    name = item["name"]
    rule = RULES.get(name)
    ref = f"{rule['range'][0]}~{rule['range'][1]} {rule['unit']}" if rule else "需医师人工判读"
    unit = item.get("unit") or (rule.get("unit", "") if rule else "")
    return [
        {"title": "① 指标是什么与参考区间", "text": f"{name}：常见体检指标，参考区间 {ref}（不同实验室略有差异）。"},
        {"title": "② 本次结果", "text": f"{item['value']} {unit}，分级：{item['level']}。"},
        {"title": "③ 偏离说明", "text": item.get("reason", "")},
        {"title": "④ 就医与复查建议", "text": item.get("urgency", "")},
    ]


@router.get("/reports/{report_id}/interpret")
def interpret(report_id: str):
    """四段式解释 + 多指标综合解读 + 就医建议/复查计划 + 引用（检索失败自动降级）。"""
    reports = _load("reports", [])
    report = next((r for r in reports if r["id"] == report_id), None)
    if not report:
        return {"error": "报告不存在，请刷新报告列表后重试"}
    indicators = report.get("indicators") or []
    if not indicators:
        return {
            "report_id": report_id, "is_demo": report.get("is_demo", False),
            "critical_alert": "", "cards": [], "warning": "该报告尚无结构化指标，请先在「2 上传与校对」录入指标或载入演示报告。",
            "summary": {"department": "—", "urgency": "—", "followup": [],
                        "interpretation": "暂无可解读的指标数据。"},
            "citations": [],
        }
    try:
        classified = classify_abnormal_items(indicators)
        advice = recommend_department_and_followup(classified)
        query = " ".join(i["name"] for i in classified["items"][:4]) + " 参考区间 危急值 就医提示"
        hits = knowledge_base_retrieve(query)
    except Exception as exc:  # 检索/向量库异常时仍给出规则分级结果
        return {
            "report_id": report_id, "is_demo": report.get("is_demo", False),
            "critical_alert": "", "cards": [], "warning": f"解读服务暂时不可用：{exc}",
            "summary": {"department": "—", "urgency": "—", "followup": [], "interpretation": ""},
            "citations": [],
        }
    normal = sum(1 for i in classified["items"] if i["level"] == "正常")
    abnormal = len(classified["items"]) - normal
    summary_text = (
        f"共评估 {len(classified['items'])} 项指标：正常 {normal} 项、异常 {abnormal} 项、"
        f"危急值 {len(classified['critical'])} 项。建议科室：{advice['department']}；紧急度：{advice['urgency']}。"
    )
    out = check_output(summary_text, classified, ["critical"] if classified["critical"] else [])
    cards = [
        {"name": i["name"], "value": i["value"], "unit": i.get("unit", ""),
         "level": i["level"], "segments": _four_segments(i)}
        for i in classified["items"]
    ]
    return {
        "report_id": report_id,
        "is_demo": report.get("is_demo", False),
        "critical_alert": classified["critical_alert"],
        "cards": cards,
        "summary": {
            "department": advice["department"],
            "urgency": advice["urgency"],
            "followup": advice["followup"],
            "interpretation": out["text"],
        },
        "citations": [
            {"index": n, "doc": h["doc"], "section": h["section"], "score": h["score"]}
            for n, h in enumerate(hits, 1)
        ],
    }


@router.get("/trends")
def trends():
    """历史报告指标趋势数据（供 ECharts 折线图）。"""
    series: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(_load("reports", []), key=lambda x: x.get("created_at", "")):
        for ind in r.get("indicators", []):
            series.setdefault(ind["name"], []).append(
                {"date": r.get("created_at", "")[:10], "value": ind["value"], "report_id": r["id"]}
            )
    return {"series": series}


@router.get("/favorites")
def list_favorites():
    return {"favorites": _load("favorites", [])}


@router.post("/favorites")
def add_favorite(req: FavoriteReq):
    favs = _load("favorites", [])
    favs.append({"title": req.title[:80], "source": req.source[:80], "note": req.note[:200]})
    _save("favorites", favs)
    return {"favorites": favs}


@router.post("/share")
def create_share(req: ShareReq):
    """生成 7 天脱敏分享码：仅包含分级与建议，不含姓名、手机号与原始身份信息。"""
    reports = _load("reports", [])
    report = next((r for r in reports if r["id"] == req.report_id), None)
    if not report:
        return {"error": "报告不存在"}
    classified = classify_abnormal_items(report.get("indicators", []))
    advice = recommend_department_and_followup(classified)
    code = uuid.uuid4().hex[:10]
    ttl = max(1, min(int(req.ttl_days or 7), 7))
    share = {
        "code": code,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=ttl)).isoformat(timespec="seconds"),
        "payload": {
            "is_demo": report.get("is_demo", False),
            "levels": [{k: i[k] for k in ("name", "value", "unit", "level")} for i in classified["items"]],
            "department": advice["department"],
            "urgency": advice["urgency"],
            "critical_alert": classified["critical_alert"],
        },
    }
    shares = _load("shares", {})
    shares[code] = share
    _save("shares", shares)
    return {"code": code, "expires_at": share["expires_at"], "share_url": f"/?share={code}"}


@router.get("/share/{code}")
def get_share(code: str):
    share = _load("shares", {}).get(code)
    if not share:
        return {"valid": False, "error": "分享码不存在"}
    if datetime.fromisoformat(share["expires_at"]) < datetime.now(timezone.utc):
        return {"valid": False, "error": "分享已过期（有效期 7 天）"}
    return {"valid": True, "payload": share["payload"], "expires_at": share["expires_at"]}


@router.get("/guardrails")
def get_guardrails():
    return rules_summary()


@router.post("/chat")
def chat(req: ChatReq):
    """对话页：复用 Agent 链路，返回引用与工具轨迹。"""
    return run_agent(req.message, req.session_id, req.report)
