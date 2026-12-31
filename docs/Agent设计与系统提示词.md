# Agent 设计与系统提示词（D2）

## 1. 四类意图与路由规则

| 意图 | 触发条件 | 处理策略 |
|---|---|---|
| `knowledge_qa` | 指标含义、参考区间、健康科普提问 | 调用工具 1 检索，命中则带 `[1]` 引用回答；无命中则拒答 |
| `tool_call` | 明确要求分级、科室、紧急度、复查计划，或文本中带指标数值 | 调用工具 2 → 工具 3 → 工具 1，三步编排 |
| `report_evaluate` | 上传/选择演示报告，或含「解读/评估/这份报告」等词 | 同三步编排；缺指标槽位时先反问补全 |
| `chitchat_or_out_of_scope` | 急症红旗/自伤/处方诊断请求，或问候、非健康超纲问题 | 红旗与处方请求改口拦截；超纲问题检索后拒答；问候说明边界 |

槽位提取：年龄（`NN 岁`）、性别、11 类常见指标与数值；缺关键槽位时反问，不臆测。

## 2. 三个工具（入参 / 出参）

1. `knowledge_base_retrieve(query)`：封装 D1 检索管线（Top-K=5、阈值 0.65），输出 `hits[{text, doc, section, score}]`。
2. `classify_abnormal_items(indicators)`：五级分级（正常 / 轻度异常 / 中度异常 / 重度异常 / 危急值），按偏离度分层；危急值单独置顶输出 `critical_alert`，明确「立即急诊，不得等待观察或自行用药」。
3. `recommend_department_and_followup(classified)`：按指标映射科室与紧急度，输出复查计划；存在危急值时统一指向急诊科并禁止等待观察。

## 3. 多步编排与降级

- 主链路：`意图路由 → 槽位检查 → 分级 → 科室/复查 → 知识库检索 → 系统提示词拼装 → 模型生成（最多 2 次重试）→ 链路留痕`。
- 模型不可用或 Key 未配置时自动降级为规则化回答，标注 `[降级模式]`，保证答辩演示不中断；`degraded` 与 `llm_retries` 写入日志。
- 安全护栏前置：胸痛/呼吸困难/一侧无力/自伤等红旗立即建议 120；开药、处方、确诊请求拒答；全局免责声明。

## 4. 系统提示词全文

见 `app/agent/prompts.py` 中的 `SYSTEM_PROMPT` 常量（已按开题要求全文入仓，涵盖角色、三类工具、引用规则、危急值强提醒、急症/处方拦截、反问补全、演示数据标注与免责声明）。

## 5. 链路轨迹字段与查询

`logs/trace_YYYYMMDD.jsonl` 每条记录包含：`trace_id`、`timestamp`、`session_id`、`intent`、`guardrail_flags`、`slots`、`query`、`retrieved`、`tool_calls`（工具名/入参/出参摘要）、`model_output`、`degraded`、`llm_retries`、`latency_ms`。

通过 `GET /api/agent/trace/{trace_id}` 可查询单条完整轨迹，供答辩现场展示。
