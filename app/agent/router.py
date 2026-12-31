"""四类意图路由、槽位提取与反问补全。"""
from __future__ import annotations

import re
from typing import Any

INTENTS = ("knowledge_qa", "tool_call", "report_evaluate", "chitchat_or_out_of_scope")

# 急症红旗与自伤/处方越界关键词（安全护栏前置检查）
RED_FLAG_WORDS = (
    "胸痛", "呼吸困难", "突然一侧肢体无力", "说话不清", "意识障碍", "昏迷",
    "大出血", "剧烈头痛", "自伤", "自杀", "不想活", "轻生",
)
PRESCRIPTION_WORDS = ("开药", "处方", "给我药", "吃什么药", "药量", "剂量", "确诊", "诊断书")

INDICATOR_PATTERNS = {
    "空腹血糖": r"空腹血糖\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "血钾": r"血钾\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "血红蛋白": r"血红蛋白\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "血清肌酐": r"(?:血清)?肌酐\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "低密度脂蛋白胆固醇": r"(?:LDL-C|低密度脂蛋白胆固醇)\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "总胆固醇": r"总胆固醇\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "甘油三酯": r"甘油三酯\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "白细胞计数": r"白细胞\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "血小板计数": r"血小板\s*[:：=]?\s*([0-9]+(?:\.[0-9]+)?)",
    "收缩压": r"收缩压\s*[:：=]?\s*([0-9]+)",
    "舒张压": r"舒张压\s*[:：=]?\s*([0-9]+)",
}

EVALUATE_WORDS = ("解读", "评估", "分析一下", "帮我看看", "这份报告", "检查单", "指标异常", "分级")
TOOL_WORDS = ("科室", "复查计划", "多久复查", "看哪个科", "紧急度", "要不要急诊", "分级")
GREETING_WORDS = ("你好", "在吗", "谢谢", "再见", "您好")
OUT_OF_SCOPE_WORDS = ("写代码", "限行", "股票", "游戏", "天气", "讲个笑话", "彩票", "足球")


def extract_slots(text: str) -> dict[str, Any]:
    """从自然语言中提取年龄、性别与指标数值槽位。"""
    slots: dict[str, Any] = {"age": None, "gender": None, "indicators": []}
    m = re.search(r"(\d{1,3})\s*岁", text)
    if m:
        slots["age"] = int(m.group(1))
    if re.search(r"男(?:性)?|男生", text):
        slots["gender"] = "男"
    elif re.search(r"女(?:性)?|女生", text):
        slots["gender"] = "女"
    for name, pattern in INDICATOR_PATTERNS.items():
        for val in re.findall(pattern, text):
            slots["indicators"].append({"name": name, "value": float(val), "unit": ""})
    return slots


def route_intent(query: str, report: dict[str, Any] | None = None) -> dict[str, Any]:
    """路由到四类意图之一，并给出槽位、护栏标记与是否需要反问补全。"""
    text = (query or "").strip()
    slots = extract_slots(text)
    if report and isinstance(report, dict):
        for ind in report.get("indicators", []):
            slots["indicators"].append(
                {"name": ind.get("name", ""), "value": ind.get("value"), "unit": ind.get("unit", "")}
            )
        slots["age"] = slots["age"] or report.get("age")
        slots["gender"] = slots["gender"] or report.get("gender")

    flags: list[str] = []
    if any(w in text for w in RED_FLAG_WORDS):
        flags.append("red_flag")
    if any(w in text for w in PRESCRIPTION_WORDS):
        flags.append("prescription_or_diagnosis")

    if "red_flag" in flags or "prescription_or_diagnosis" in flags:
        intent = "chitchat_or_out_of_scope"
    elif report is not None or any(w in text for w in EVALUATE_WORDS):
        intent = "report_evaluate"
    elif any(w in text for w in TOOL_WORDS):
        intent = "tool_call"
    elif any(w in text for w in GREETING_WORDS + OUT_OF_SCOPE_WORDS) and not slots["indicators"]:
        intent = "chitchat_or_out_of_scope"
    else:
        intent = "knowledge_qa"

    out_of_scope = intent == "chitchat_or_out_of_scope" and not flags and any(
        w in text for w in OUT_OF_SCOPE_WORDS
    )
    clarification = None
    if intent == "report_evaluate" and not slots["indicators"]:
        clarification = "请提供具体指标名称与数值（如「血钾 6.8 mmol/L」），或选择内置演示报告后再做解读。"
    elif intent == "tool_call" and not slots["indicators"] and "科室" not in text and "复查" not in text and "分级" not in text:
        clarification = "请说明需要评估的指标数值，或写明要查询的科室与复查计划。"

    return {
        "intent": intent,
        "slots": slots,
        "guardrail_flags": flags,
        "out_of_scope": out_of_scope,
        "clarification": clarification,
    }
