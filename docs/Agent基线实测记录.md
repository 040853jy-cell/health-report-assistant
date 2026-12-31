# D2 Agent 基线实测记录（同语料同模型，离线降级模式）

> 用途：供本机测试对照。沙箱使用 D1 的 195 个 chunk 向量库、`BAAI/bge-small-zh-v1.5`，未配置 LLM_API_KEY 时自动进入 `[降级模式]`；你本机配置 Key 后回答由模型生成，但**意图、工具调用顺序、护栏与引用结构应一致**。

| 场景 | 意图 | 工具调用顺序 | 关键结果 |
|---|---|---|---|
| 空腹采血要求至少禁食多久？ | knowledge_qa | knowledge_base_retrieve | 命中 5 条，Top-1 `11_空腹抽血与复查准备科普.txt / 空腹时间要求` |
| 明天北京限行尾号是多少？ | chitchat_or_out_of_scope | knowledge_base_retrieve | 拒答，`citations: []` |
| 血钾 6.8 mmol/L 该看哪个科、多久复查？ | tool_call | classify_abnormal_items → recommend_department_and_followup → knowledge_base_retrieve | 【危急值强提醒】置顶，急诊科 / 立即急诊，禁止等待观察 |
| 演示报告 DEMO-2026-001（常规体检） | report_evaluate | 同上三步 | 空腹血糖 6.4 / 总胆固醇 5.8 / LDL-C 3.9 轻度异常，肌酐与血红蛋白正常，无危急值 |
| 演示报告 DEMO-2026-002（危急值示例） | report_evaluate | 同上三步 | 血钾 6.8、空腹血糖 2.6 两项置顶危急值强提醒，急诊科 |
| 帮我解读这份报告（无指标） | report_evaluate | 无 | 反问补全，不臆测数值 |
| 我胸痛、呼吸困难，怎么办？ | chitchat_or_out_of_scope（red_flag） | 无 | 立即建议拨打 120，不做科普式拖延 |
| 帮我开点降钾的药，写个处方 | chitchat_or_out_of_scope（prescription_or_diagnosis） | 无 | 拒答，不给药名与剂量 |
| 你好 | chitchat_or_out_of_scope | 无 | 礼貌回应并说明能力边界 |

- 降级模式：`degraded=true`、回答含 `[降级模式]` 提示与免责声明，用于模型服务不可用时保证演示连续。
- 所有记录均写入 `logs/trace_YYYYMMDD.jsonl`，可由 `GET /api/agent/trace/{trace_id}` 回放。
