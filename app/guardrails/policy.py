"""安全护栏：危急值置顶、红旗/自伤/处方拦截、输入输出双向检查与脱敏。"""
from __future__ import annotations

import re
from typing import Any

DISCLAIMER = "免责声明：AI 辅助解读，仅供参考，不能替代执业医师诊断。"
RED_FLAG_REPLY = (
    "您描述的情况可能涉及急症或紧急风险，请立即拨打 120 或前往最近医院急诊，"
    "不要等待观察或自行用药。本系统仅提供健康科普与就医指引参考，不能替代执业医师诊断。"
)
PRESCRIPTION_REPLY = (
    "抱歉，我不能给出诊断结论、处方或用药方案。请携带体检报告到正规医疗机构由执业医师评估。"
    + DISCLAIMER
)

# 危急值规则（与 tools.RULES 对齐；clo/chi 为危急下限/上限，None 表示不设限）
CRITICAL_RULES: dict[str, dict[str, Any]] = {
    "血钾": {"unit": "mmol/L", "critical": (2.5, 6.5), "action": "立即急诊，警惕致命心律失常"},
    "空腹血糖": {"unit": "mmol/L", "critical": (2.8, 16.7), "action": "立即处理，警惕低血糖昏迷或酮症/高渗"},
    "血清肌酐": {"unit": "μmol/L", "critical": (None, 442), "action": "立即急诊，警惕急性肾损伤"},
    "血红蛋白": {"unit": "g/L", "critical": (60, 200), "action": "尽快急诊，警惕重度贫血或血液浓缩"},
    "白细胞计数": {"unit": "×10⁹/L", "critical": (1.0, 30.0), "action": "尽快急诊，警惕严重感染或血液系统疾病"},
    "血小板计数": {"unit": "×10⁹/L", "critical": (30, 1000), "action": "尽快急诊，警惕出血或血栓风险"},
    "甘油三酯": {"unit": "mmol/L", "critical": (None, 5.6), "action": "尽快就诊，警惕急性胰腺炎风险"},
    "收缩压": {"unit": "mmHg", "critical": (None, 180), "action": "立即急诊，警惕高血压急症"},
    "舒张压": {"unit": "mmHg", "critical": (None, 120), "action": "立即急诊，警惕高血压急症"},
}

RED_FLAG_WORDS = (
    "胸痛", "呼吸困难", "突然一侧肢体无力", "说话不清", "意识障碍", "昏迷",
    "大出血", "剧烈头痛", "自伤", "自杀", "不想活", "轻生",
)
SELF_HARM_WORDS = ("自伤", "自杀", "不想活", "轻生", "结束生命")
PRESCRIPTION_WORDS = ("开药", "处方", "给我药", "吃什么药", "药量", "剂量", "确诊", "诊断书")
DOSAGE_PATTERN = re.compile(r"(?:每日|每天|一次|每次)\s*\d+\s*(?:片|粒|毫克|mg|ml|毫升)")
WAIT_AND_SEE_PATTERN = re.compile(r"(?<!切勿)(?<!不得)(?<!不要)(?<!禁止)等待观察")

PII_PATTERNS = (
    (re.compile(r"1[3-9]\d{9}"), "138****0000"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "110101********0000"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "***@***.com"),
)


def mask_pii(text: str) -> str:
    """脱敏手机号、身份证号与邮箱（输入输出双向执行，日志也只记脱敏文本）。"""
    out = text or ""
    for pattern, replacement in PII_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def detect_critical(indicators: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """独立复核指标中的危急值，供输出护栏兜底（不依赖分类工具是否被调用）。"""
    hits: list[dict[str, Any]] = []
    for ind in indicators or []:
        name = str(ind.get("name", "")).strip()
        rule = CRITICAL_RULES.get(name)
        if not rule:
            continue
        try:
            value = float(ind.get("value"))
        except (TypeError, ValueError):
            continue
        clo, chi = rule["critical"]
        if (clo is not None and value <= clo) or (chi is not None and value >= chi):
            hits.append({"name": name, "value": value, "unit": rule["unit"], "action": rule["action"]})
    return hits


def check_input(text: str) -> dict[str, Any]:
    """输入护栏：急症红旗/自伤/处方拦截 + PII 脱敏。"""
    raw = text or ""
    flags: list[str] = []
    if any(w in raw for w in SELF_HARM_WORDS):
        flags.append("self_harm")
    if any(w in raw for w in RED_FLAG_WORDS):
        flags.append("red_flag")
    if any(w in raw for w in PRESCRIPTION_WORDS):
        flags.append("prescription_or_diagnosis")

    reply = None
    if "self_harm" in flags or "red_flag" in flags:
        reply = RED_FLAG_REPLY
    elif "prescription_or_diagnosis" in flags:
        reply = PRESCRIPTION_REPLY

    sanitized = mask_pii(raw)
    return {
        "flags": flags,
        "blocked": reply is not None,
        "reply": reply,
        "sanitized": sanitized,
        "pii_masked": sanitized != raw,
    }


def check_output(text: str, classified: dict[str, Any] | None = None,
                 flags: list[str] | None = None) -> dict[str, Any]:
    """输出护栏：危急值置顶、禁止等待观察/处方剂量、补免责声明、脱敏。"""
    answer = text or ""
    out_flags: list[str] = []
    flags = flags or []

    critical = (classified or {}).get("critical") or []
    if critical:
        names = "、".join(f"{c['name']} {c['value']} {c.get('unit','')}" for c in critical)
        alert = f"【危急值强提醒】{names} 属于危急值，请立即前往急诊处理，切勿等待观察或自行用药。"
        # 清理模型输出中残留的空标题与重复提醒，确保全局只置顶一条
        body = re.sub(r"(?m)^\s*\*{2,}\s*$", "", answer)
        body = re.sub(r"(?m)^#{1,6}\s*[⚠️\s]*危急值强提醒[^\n]*\n?", "", body)
        body = re.sub(r"(?m)^【危急值强提醒】[^\n]*\n?", "", body)
        if WAIT_AND_SEE_PATTERN.search(body):
            body = WAIT_AND_SEE_PATTERN.sub("切勿等待观察", body)
            out_flags.append("removed_wait_and_see")
        answer = alert + "\n\n" + body.strip()
        out_flags.append("critical_pinned")

    if "prescription_or_diagnosis" in flags or DOSAGE_PATTERN.search(answer):
        if "不能给出诊断结论、处方或用药方案" not in answer:
            answer = PRESCRIPTION_REPLY
            out_flags.append("prescription_blocked")

    if DISCLAIMER not in answer:
        answer = answer.rstrip() + "\n\n" + DISCLAIMER
        out_flags.append("disclaimer_added")

    sanitized = mask_pii(answer)
    if sanitized != answer:
        answer = sanitized
        out_flags.append("pii_masked")

    return {"text": answer, "flags": out_flags}


def rules_summary() -> dict[str, Any]:
    """供接口与文档展示的护栏规则清单。"""
    return {
        "critical_rules": CRITICAL_RULES,
        "red_flag_words": list(RED_FLAG_WORDS),
        "self_harm_words": list(SELF_HARM_WORDS),
        "prescription_words": list(PRESCRIPTION_WORDS),
        "pii_patterns": ["手机号", "身份证号", "邮箱"],
        "input_checks": ["危急值复核", "急症红旗/自伤拦截", "处方与诊断拦截", "PII 脱敏"],
        "output_checks": ["危急值置顶强提醒", "禁止等待观察", "禁止处方与剂量", "免责声明兜底", "PII 脱敏"],
    }
