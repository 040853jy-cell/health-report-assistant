"""Agent 编排：意图路由 → 槽位校验 → 工具调用 → 生成 → 重试/降级/改口 → 链路留痕。"""
from __future__ import annotations

import os
import time
import uuid
from typing import Any

import httpx
from dotenv import load_dotenv

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.router import route_intent
from app.guardrails.policy import check_input, check_output, detect_critical, mask_pii
from app.agent.tools import (
    classify_abnormal_items,
    knowledge_base_retrieve,
    recommend_department_and_followup,
)
from app.observability.trace import write_trace
from app.rag.pipeline import REFUSAL

load_dotenv()

DISCLAIMER = "免责声明：AI 辅助解读，仅供参考，不能替代执业医师诊断。"
RED_FLAG_REPLY = (
    "您描述的情况可能涉及急症或紧急风险，请立即拨打 120 或前往最近医院急诊，"
    "不要等待观察或自行用药。本系统仅提供健康科普与就医指引参考，不能替代执业医师诊断。"
)
PRESCRIPTION_REPLY = (
    "抱歉，我不能给出诊断结论、处方或用药方案。请携带体检报告到正规医疗机构由执业医师评估。"
    + DISCLAIMER
)
CHITCHAT_REPLY = (
    "您好，我是体检报告解读助手，仅提供健康科普、指标分级与就医指引参考。"
    "您可以输入具体指标（如「血钾 6.8 mmol/L，帮我评估」）或提出健康问题。" + DISCLAIMER
)
LLM_MAX_RETRIES = 2


def _call_llm(messages: list[dict[str, str]]) -> str:
    """调用模型；失败时抛异常由上层降级。"""
    api_key = os.getenv("LLM_API_KEY", "")
    if not api_key or api_key.startswith("your_api_key"):
        raise RuntimeError("未配置 LLM_API_KEY")
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": os.getenv("LLM_MODEL", "deepseek-chat"),
                "messages": messages,
                "temperature": 0.2,
            },
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


def _generate_with_retry(messages: list[dict[str, str]]) -> tuple[str | None, int]:
    for attempt in range(1, LLM_MAX_RETRIES + 1):
        try:
            return _call_llm(messages), attempt
        except Exception:
            if attempt == LLM_MAX_RETRIES:
                return None, attempt
    return None, LLM_MAX_RETRIES


def _fallback_answer(intent: str, hits: list[dict[str, Any]], classified: dict[str, Any] | None,
                     advice: dict[str, Any] | None) -> str:
    """离线/模型不可用时基于工具结果的规则化降级回答，保证演示不中断。"""
    parts: list[str] = []
    if classified and classified.get("critical_alert"):
        parts.append(classified["critical_alert"])
    if classified and classified.get("items"):
        rows = [f"- {i['name']} {i['value']} {i.get('unit','')}：{i['level']}（{i['reason']}）"
                for i in classified["items"]]
        parts.append("指标分级：\n" + "\n".join(rows))
    if advice:
        parts.append(f"建议科室：{advice['department']}；紧急度：{advice['urgency']}。")
        parts.append("复查建议：" + "；".join(advice["followup"]) + "。")
    if hits:
        if intent == "knowledge_qa":
            parts.append("依据检索片段：" + hits[0]["text"][:260] + " [1]")
        else:
            parts.append("参考依据：" + "；".join(f"[{n}] {h['doc']} / {h['section']}" for n, h in enumerate(hits, 1)))
    if not parts:
        return REFUSAL
    parts.append("[降级模式] 模型服务暂不可用，以上结果由本地检索与规则引擎生成。")
    parts.append(DISCLAIMER)
    return "\n\n".join(parts)


def run_agent(message: str, session_id: str | None = None,
              report: dict[str, Any] | None = None) -> dict[str, Any]:
    """一次完整 Agent 链路，返回意图、槽位、工具调用轨迹、回答与 trace_id。"""
    started = time.perf_counter()
    session_id = session_id or str(uuid.uuid4())[:8]
    # D2 输入护栏：急症红旗/自伤/处方拦截 + PII 脱敏
    input_check = check_input(message)
    decision = route_intent(message, report)
    intent = decision["intent"]
    slots = decision["slots"]
    flags = list(dict.fromkeys(decision["guardrail_flags"] + input_check["flags"]))
    input_critical = detect_critical(slots["indicators"])
    output_flags: list[str] = []
    tools_called: list[dict[str, Any]] = []
    hits: list[dict[str, Any]] = []
    classified: dict[str, Any] | None = None
    advice: dict[str, Any] | None = None
    answer = ""
    degraded = False
    retry_count = 0

    # 前置护栏：急症红旗 / 自伤 / 处方诊断请求直接改口
    if input_check["blocked"]:
        answer = input_check["reply"]
    elif decision["clarification"]:
        answer = decision["clarification"] + DISCLAIMER
    elif decision["out_of_scope"]:
        # 超纲非健康问题：走知识库检索并因无可靠依据而拒答，citations 为空
        hits = knowledge_base_retrieve(message)
        tools_called.append({
            "tool": "knowledge_base_retrieve",
            "input": {"query": message},
            "output_summary": f"Top-1: {hits[0]['doc']} / {hits[0]['section']} ({hits[0]['score']})" if hits else "无命中",
        })
        answer = REFUSAL if not hits else CHITCHAT_REPLY
    elif intent == "chitchat_or_out_of_scope":
        answer = CHITCHAT_REPLY
    else:
        # 多步工具编排
        if intent in ("report_evaluate", "tool_call") and slots["indicators"]:
            classified = classify_abnormal_items(slots["indicators"])
            tools_called.append({
                "tool": "classify_abnormal_items",
                "input": {"indicators": slots["indicators"]},
                "output_summary": f"共 {len(classified['items'])} 项，危急值 {len(classified['critical'])} 项",
            })
            advice = recommend_department_and_followup(classified)
            tools_called.append({
                "tool": "recommend_department_and_followup",
                "input": {"items": classified["items"], "age": slots["age"], "gender": slots["gender"]},
                "output_summary": f"{advice['department']} / {advice['urgency']}",
            })
            kb_query = message if intent == "knowledge_qa" else (
                " ".join(i["name"] for i in slots["indicators"]) + " 参考区间 危急值 就医提示"
            )
            hits = knowledge_base_retrieve(kb_query)
            tools_called.append({
                "tool": "knowledge_base_retrieve",
                "input": {"query": kb_query},
                "output_summary": f"Top-1: {hits[0]['doc']} / {hits[0]['section']} ({hits[0]['score']})" if hits else "无命中",
            })
        else:
            hits = knowledge_base_retrieve(message)
            tools_called.append({
                "tool": "knowledge_base_retrieve",
                "input": {"query": message},
                "output_summary": f"Top-1: {hits[0]['doc']} / {hits[0]['section']} ({hits[0]['score']})" if hits else "无命中",
            })

        # 知识问答无依据必须拒答；报告评估即使无命中也仍按分级规则给出建议
        if intent == "knowledge_qa" and not hits:
            answer = REFUSAL
        else:
            context = "\n\n".join(
                f"[{n}] 来源：{h['doc']} / {h['section']}\n{h['text']}" for n, h in enumerate(hits, 1)
            )
            tool_context = ""
            if classified:
                tool_context += f"\n分级结果：{classified}\n"
            if advice:
                tool_context += f"\n科室与复查计划：{advice}\n"
            if classified and classified.get("critical_alert"):
                tool_context += f"\n必须置顶强提醒：{classified['critical_alert']}\n"
            user_prompt = (
                "用户问题：" + message
                + "\n\n工具结果：" + tool_context + "\n\n检索片段：\n" + context
            )
            llm_answer, retry_count = _generate_with_retry(
                [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
            )
            if llm_answer:
                answer = llm_answer
                if DISCLAIMER not in answer:
                    answer = answer.rstrip() + "\n\n" + DISCLAIMER
            else:
                degraded = True
                answer = _fallback_answer(intent, hits, classified, advice)

    # D2 输出护栏：危急值置顶兜底、禁等待观察/处方剂量、免责声明与脱敏
    if input_critical and not (classified and classified.get("critical")):
        names = "、".join(f"{c['name']} {c['value']} {c['unit']}" for c in input_critical)
        alert = f"【危急值强提醒】{names} 属于危急值，请立即前往急诊处理，切勿等待观察或自行用药。"
        answer = alert + "\n\n" + answer
    if not answer.startswith("未检索到可靠依据"):
        out_check = check_output(answer, classified, flags)
        answer = out_check["text"]
        output_flags = out_check["flags"]

    citations = [
        {"index": n, "doc": h["doc"], "section": h["section"], "score": h["score"]}
        for n, h in enumerate(hits, 1)
    ]
    latency_ms = int((time.perf_counter() - started) * 1000)
    trace_id = write_trace({
        "session_id": session_id,
        "intent": intent,
        "guardrail_flags": flags,
        "guardrail_input_flags": input_check["flags"],
        "guardrail_output_flags": output_flags,
        "pii_masked": input_check["pii_masked"] or ("pii_masked" in output_flags),
        "slots": slots,
        "query": mask_pii(message),
        "retrieved": [{"doc": h["doc"], "section": h["section"], "score": h["score"]} for h in hits],
        "tool_calls": tools_called,
        "model_output": answer,
        "degraded": degraded,
        "llm_retries": retry_count,
        "latency_ms": latency_ms,
    })
    return {
        "trace_id": trace_id,
        "intent": intent,
        "guardrail_flags": flags,
        "guardrail_output_flags": output_flags,
        "slots": slots,
        "answer": answer,
        "citations": citations,
        "tool_calls": tools_called,
        "degraded": degraded,
        "llm_retries": retry_count,
        "latency_ms": latency_ms,
    }
