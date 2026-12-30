# 体检报告解读助手（D0 骨架）

> 定位：医疗 AIGC 评估解读型项目；三要素 = RAG 检索增强 + Agent 智能体 + Docker 部署。
> 当前进度：D0（2026-12-30），已完成六层架构骨架与「提问 → 检索 → 带引用回答」最小闭环。
> 免责声明：本系统仅提供健康科普与就医指引参考，不替代执业医师诊断、治疗或处方。

## 1. 环境要求
- Python 3.11（Anaconda 虚拟环境）
- Docker Desktop（D0 仅验证引擎；D4 编写 Dockerfile / docker-compose.yml）
- Git + GitHub 仓库
- 模型 API Key（如 DeepSeek，OpenAI 兼容接口）；首次运行自动下载中文 embedding 模型约 95MB

## 2. 配置说明
```bash
cp .env.example .env
# 编辑 .env，填写 LLM_API_KEY（.env 已在 .gitignore 中，严禁提交）
```

## 3. 启动步骤（D0 本地版）
```bash
conda activate health-aigc
pip install -r requirements.txt
python scripts/build_kb.py          # 用 data/corpus 下样例语料建库
uvicorn app.main:app --reload --port 8000
```
浏览器打开 `http://127.0.0.1:8000/docs` 测试 `POST /api/ask`；也可执行：
```bash
curl -X POST http://127.0.0.1:8000/api/ask -H "Content-Type: application/json" -d "{\"question\":\"空腹血糖低于多少需要立即就医？\"}"
```

## 4. 目录结构（对应六层架构）
| 目录 | 架构层 | 说明 |
|---|---|---|
| `app/main.py`、`app/api/` | 接入层 | FastAPI 接口、会话管理（D2 扩展） |
| `app/agent/` | 编排层 | 四类意图路由、工具编排（D2 实现） |
| `app/rag/` | 能力层 | 切分、embedding、Chroma 检索、带引用生成 |
| `app/rules/`、`app/tools/` | 能力层 | 五级分级、分诊与业务工具（D2/D3 实现） |
| `data/corpus/`、`data/chroma/` | 数据层 | 公开语料与向量库（D1 扩充） |
| `app/observability/`、`logs/`、`Dockerfile` | 基础设施层 | 链路日志、容器化（D4 实现） |
| `docs/` | 文档 | 说明书补章、开题应答、计划书、日志、问题清单、测试用例 |

## 5. 测试方法
- 建库后提问「空腹血糖低于多少需要立即就医？」，应返回带 `[1]` 引用与免责声明的回答；
- 提问「明天北京限行尾号是多少？」，应返回「未检索到可靠依据」拒答；
- 查看 `logs/trace_YYYYMMDD.jsonl`，应含意图、检索片段与相似度、工具调用、模型输出、耗时。

## 6. 常见问题
- **首次建库很慢**：国产 embedding 模型首次下载约 95MB，属正常现象。
- **未配置密钥报错**：检查 `.env` 是否由 `.env.example` 复制并填写 `LLM_API_KEY`。
- **Chroma 向量维度变化**：更换 `EMBEDDING_MODEL` 后需删除 `data/chroma/` 并重新执行 `python scripts/build_kb.py`。
- **拒绝回答属正常**：相似度低于 `SIM_THRESHOLD` 时拒答，是开题要求的护栏行为，非故障。
