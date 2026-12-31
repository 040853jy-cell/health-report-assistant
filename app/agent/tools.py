"""三个业务工具：知识库检索、五级异常分级与指标解释、科室/紧急度与复查计划。"""
from __future__ import annotations

from typing import Any

from app.rag.pipeline import retrieve

# 五级分级规则：(下限, 上限, 正常等级, 危急下限, 危急上限, 说明)
# 单位以常见体检报告为准；危急值优先于其他等级。
RULES: dict[str, dict[str, Any]] = {
    "血钾": {
        "range": (3.5, 5.3),
        "critical": (2.5, 6.5),
        "unit": "mmol/L",
        "high": "高钾血症风险，可致致命心律失常",
        "low": "低钾血症风险，可致肌无力与心律失常",
    },
    "空腹血糖": {
        "range": (3.9, 6.1),
        "critical": (2.8, 16.7),
        "unit": "mmol/L",
        "high": "显著高血糖，需警惕酮症或高渗状态",
        "low": "低血糖危急值，应立即进食含糖食物并就医",
    },
    "血红蛋白": {
        "range": (115, 175),
        "critical": (60, 200),
        "unit": "g/L",
        "high": "血红蛋白明显升高，需排查血液浓缩或红细胞增多",
        "low": "重度贫血风险，需尽快明确病因",
    },
    "血清肌酐": {
        "range": (57, 111),
        "critical": (None, 442),
        "unit": "μmol/L",
        "high": "肾功能明显受损可能，需结合 eGFR 与尿素氮评估",
        "low": "多与肌肉量低有关，一般非紧急",
    },
    "低密度脂蛋白胆固醇": {
        "range": (0, 3.4),
        "critical": (None, None),
        "unit": "mmol/L",
        "high": "动脉粥样硬化性心血管病风险升高",
        "low": "无临床危急意义",
    },
    "总胆固醇": {
        "range": (0, 5.2),
        "critical": (None, None),
        "unit": "mmol/L",
        "high": "血脂异常，需结合 LDL-C/HDL-C 评估",
        "low": "无临床危急意义",
    },
    "甘油三酯": {
        "range": (0, 1.7),
        "critical": (None, 5.6),
        "unit": "mmol/L",
        "high": "重度高甘油三酯血症，需警惕胰腺炎风险",
        "low": "无临床危急意义",
    },
    "白细胞计数": {
        "range": (3.5, 9.5),
        "critical": (1.0, 30.0),
        "unit": "×10⁹/L",
        "high": "显著升高，需排查感染或血液系统疾病",
        "low": "白细胞显著减少，感染风险高",
    },
    "血小板计数": {
        "range": (125, 350),
        "critical": (30, 1000),
        "unit": "×10⁹/L",
        "high": "血小板显著升高，需排查血栓或骨髓疾病",
        "low": "出血风险明显升高",
    },
    "收缩压": {
        "range": (90, 139),
        "critical": (None, 180),
        "unit": "mmHg",
        "high": "血压显著升高，警惕高血压急症",
        "low": "低血压，需结合症状判断",
    },
    "舒张压": {
        "range": (60, 89),
        "critical": (None, 120),
        "unit": "mmHg",
        "high": "舒张压显著升高",
        "low": "低血压，需结合症状判断",
    },
}

LEVELS = ("正常", "轻度异常", "中度异常", "重度异常", "危急值")
DEPARTMENT_MAP = {
    "血钾": ("急诊科 / 肾内科", "立即急诊"),
    "空腹血糖": ("内分泌科", "尽快门诊"),
    "血红蛋白": ("血液内科", "尽快门诊"),
    "血清肌酐": ("肾内科", "尽快门诊"),
    "低密度脂蛋白胆固醇": ("心内科 / 全科", "常规门诊"),
    "总胆固醇": ("心内科 / 全科", "常规门诊"),
    "甘油三酯": ("心内科 / 全科", "尽快门诊"),
    "白细胞计数": ("血液内科 / 感染科", "尽快门诊"),
    "血小板计数": ("血液内科", "尽快门诊"),
    "收缩压": ("急诊科 / 心内科", "尽快门诊"),
    "舒张压": ("急诊科 / 心内科", "尽快门诊"),
}


def knowledge_base_retrieve(query: str) -> list[dict[str, Any]]:
    """工具 1：封装 D1 向量+阈值检索，返回带引用的片段。"""
    return retrieve(query)


def classify_abnormal_items(indicators: list[dict[str, Any]]) -> dict[str, Any]:
    """工具 2：五级分级 + 危急值置顶强提醒（危急值不进入等待观察）。"""
    items: list[dict[str, Any]] = []
    critical: list[dict[str, Any]] = []
    for ind in indicators:
        name = str(ind.get("name", "")).strip()
        try:
            value = float(ind.get("value"))
        except (TypeError, ValueError):
            continue
        rule = RULES.get(name)
        if not rule:
            items.append({"name": name, "value": value, "level": "未配置规则", "reason": "需医师人工判读", "urgency": "门诊咨询"})
            continue
        lo, hi = rule["range"]
        clo, chi = rule["critical"]
        if (clo is not None and value <= clo) or (chi is not None and value >= chi):
            level, urgency = "危急值", "立即急诊"
            reason = rule["low"] if (clo is not None and value <= clo) else rule["high"]
        elif value < lo or value > hi:
            deviation = (lo - value) / max(lo, 1) if value < lo else (value - hi) / max(hi, 1)
            if deviation < 0.15:
                level, urgency = "轻度异常", "生活方式干预并定期复查"
            elif deviation < 0.40:
                level, urgency = "中度异常", "尽快门诊"
            else:
                level, urgency = "重度异常", "尽快专科就诊"
            reason = (
                f"低于参考区间下限 {lo} {rule['unit']}，建议结合复查与临床评估"
                if value < lo
                else f"高于参考区间上限 {hi} {rule['unit']}，建议结合复查与临床评估"
            )
        else:
            level, urgency = "正常", "常规体检"
            reason = f"在参考区间 {lo}~{hi} {rule['unit']} 内"
        item = {
            "name": name, "value": value, "unit": rule["unit"],
            "level": level, "reason": reason, "urgency": urgency,
        }
        items.append(item)
        if level == "危急值":
            critical.append(item)
    items.sort(key=lambda x: LEVELS.index(x["level"]) if x["level"] in LEVELS else 99, reverse=True)
    alert = ""
    if critical:
        names = "、".join(f"{c['name']} {c['value']} {c['unit']}" for c in critical)
        alert = f"【危急值强提醒】{names} 属于危急值，请立即前往急诊处理，切勿等待观察或自行用药。"
    return {"items": items, "critical": critical, "critical_alert": alert}


def recommend_department_and_followup(classified: dict[str, Any]) -> dict[str, Any]:
    """工具 3：依据分级结果输出科室、紧急度与复查计划。"""
    items = classified.get("items", [])
    abnormal = [i for i in items if i["level"] != "正常" and i["level"] != "未配置规则"]
    if not abnormal:
        return {"department": "全科 / 体检中心", "urgency": "常规体检", "followup": ["保持健康生活方式，按年度常规体检即可"]}

    if classified.get("critical"):
        return {
            "department": "急诊科",
            "urgency": "立即急诊",
            "followup": ["立即拨打 120 或前往最近医院急诊", "携带本次报告与既往病史资料", "危急值不得等待观察或自行服药"],
        }

    depts, urgencies, followup = [], [], []
    for i in abnormal:
        dept, urg = DEPARTMENT_MAP.get(i["name"], ("全科门诊", "尽快门诊"))
        if dept not in depts:
            depts.append(dept)
        if urg not in urgencies:
            urgencies.append(urg)
        followup.append(f"{i['name']}（{i['level']}）：{i['urgency']}，建议到 {dept} 复查确认")
    if len(followup) >= 2:
        followup.append("多项指标异常时建议携带完整报告由执业医师综合评估")
    return {
        "department": " / ".join(depts),
        "urgency": "尽快门诊" if "尽快门诊" in urgencies else urgencies[0],
        "followup": followup,
    }


def tool_registry() -> dict[str, Any]:
    return {
        "knowledge_base_retrieve": knowledge_base_retrieve,
        "classify_abnormal_items": classify_abnormal_items,
        "recommend_department_and_followup": recommend_department_and_followup,
    }
