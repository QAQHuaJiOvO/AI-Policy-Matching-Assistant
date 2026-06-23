# AI+政策助手

福建省政府**政策匹配助手**。核心流程：政策采集 → LLM 拆解 → 企业/个人画像 → 规则过滤 ∩ 向量召回 → LLM 精细匹配 → 可解释结果 + 对话 Agent。

设计文档基线：`design_policy_assistant.md` v2.1。

---

## 快速开始

### 1. 安装依赖

```bash
cd E:\demo\scrapling
pip install -r requirements.txt
```

### 2. 配置环境

```bash
cp .env.example .env
```

编辑 `.env`，填入你的 LLM API Key（可选）：

```bash
# Qwen DashScope（推荐，免费额度较多）
LLM_API_KEY=sk-xxxxxxxxxxxx
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen-plus

# 或 DeepSeek
# LLM_API_KEY=sk-xxxxxxxxxxxx
# LLM_BASE_URL=https://api.deepseek.com/v1
# LLM_MODEL=deepseek-chat

# Embedding（Qwen text-embedding-v2）
EMBEDDING_API_KEY=sk-xxxxxxxxxxxx
EMBEDDING_MODEL=text-embedding-v2
```

> **无 API Key 也能运行**：系统会自动降级到 Mock 实现（基于规则的伪 LLM + 确定性伪向量），Demo 仍可完整跑通。

### 3. 初始化数据库

```bash
python scripts/init_db.py
```

创建 SQLite 文件 + 7 张表（users / enterprises / individuals / policies / match_results / notifications + 自动创建）。

### 4. 写入种子数据

```bash
python scripts/seed_data.py
```

写入 10 条政策（5 企业 + 5 个人，含完整 `parse_result` JSONB）+ 1 家示例企业（宁德时代）+ 1 个示例个人（张三），并将政策向量化入库。

### 5. 运行 CLI Demo

```bash
python scripts/run_demo.py
```

演示完整流程：创建用户 → 添加企业（自动同步工商） → 补充信息 → 画像完整度 → 实时匹配 → 打印 condition_analysis → 切换个人用户重复。

### 6. 启动 API 服务

```bash
uvicorn app.main:app --reload --port 8000
```

- Swagger UI: http://localhost:8000/docs
- 前端界面: http://localhost:8000/（政策匹配 / 政策库 / 智能助手 / 数据概况）

---

## API 列表

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/users/register` | 注册用户 |
| GET | `/api/v1/users/me?user_id=` | 获取用户信息 |
| POST | `/api/v1/enterprises` | 添加企业（自动同步工商数据） |
| GET | `/api/v1/enterprises/{id}` | 获取企业画像 |
| PUT | `/api/v1/enterprises/{id}` | 更新企业补充信息 |
| GET | `/api/v1/enterprises/{id}/recommendations` | 企业政策推荐 |
| POST | `/api/v1/individuals` | 创建个人档案 |
| GET | `/api/v1/individuals/{id}` | 获取个人画像 |
| PUT | `/api/v1/individuals/{id}` | 更新个人档案 |
| GET | `/api/v1/individuals/{id}/recommendations` | 个人政策推荐 |
| GET | `/api/v1/policies` | 政策列表（分页+筛选） |
| GET | `/api/v1/policies/{id}` | 政策详情（含拆解结果） |
| POST | `/api/v1/match/realtime` | 实时匹配（无需先保存画像） |
| GET | `/api/v1/match/{id}` | 匹配详情 |
| GET | `/api/v1/profile/completeness?user_id=` | 画像完整度 |
| GET | `/api/v1/profile/guide?user_id=` | 画像完善引导 |
| POST | `/api/v1/chat` | 对话 Agent（LangGraph） |
| GET | `/api/v1/chat/{session_id}/history` | 对话历史 |
| DELETE | `/api/v1/chat/{session_id}/history` | 清除对话历史 |

### 实时匹配示例

```bash
curl -X POST http://localhost:8000/api/v1/match/realtime \
  -H "Content-Type: application/json" \
  -d '{
    "user_type": "individual",
    "profile": {
      "current_region_code": "350100",
      "education": "本科",
      "employment_status": "employed",
      "housing_type": "rent",
      "has_house_in_city": false,
      "special_identities": ["应届毕业生"]
    }
  }'
```

---

## 切换后端

所有外部依赖通过抽象层注入，修改 `.env` 即可切换，**无需改业务代码**：

| 配置项 | 可选值 | 说明 |
|--------|--------|------|
| `LLM_BACKEND` | `openai_compatible` / `mock` | LLM 后端（留空 API Key 自动降级 Mock） |
| `EMBEDDING_BACKEND` | `openai_compatible` / `mock` | Embedding 后端 |
| `VECTOR_STORE_BACKEND` | `in_memory` / `milvus` | 向量存储 |
| `CACHE_BACKEND` | `in_memory` / `redis` | 缓存后端 |
| `CRAWLER_BACKEND` | `httpx` / `mock` | 政策爬虫后端 |
| `ENTERPRISE_DATA_BACKEND` | `mock` / `qichacha` | 企业工商数据源（企查查为占位） |
| `DATABASE_URL` | `sqlite+aiosqlite:///...` / `postgresql+asyncpg://...` | 数据库 |
| `SCHEDULER_ENABLED` | `true` / `false` | APScheduler 定时任务开关 |

---

## 项目结构

```
app/
├── api/v1/              FastAPI 路由（users/enterprises/individuals/policies/matches/profile/crawler/parser/chat）
├── services/
│   ├── crawler/         [M01] 政策采集（httpx + BeautifulSoup，支持多源 CSS 选择器配置）
│   ├── parser/          [M02] LLM 拆解（结构化政策条件提取）
│   ├── profile/         [M03] 画像服务（完整度 + 向量化）
│   └── matcher/         [M04] 匹配引擎（规则过滤 ∩ 向量召回 → LLM 精细 → 排序）
├── agent/               [M08] LangGraph 对话 Agent（6 节点图 + 意图分类 + 画像提取 + RAG）
├── scheduler/           定时任务（APScheduler：采集/拆解/匹配/画像提醒）
├── static/              前端（Tailwind+Alpine CDN 零构建）
├── core/                抽象层（LLM/Embedding/VectorStore/Redis/企业数据/数据库）
├── models/              SQLAlchemy 2.0 ORM（7 张表）
├── schemas/             Pydantic v2 Schema
└── utils/               ID 生成 + 地域匹配

scripts/                 init_db / seed_data / run_demo / run_crawler / run_parser / migrate_sqlite_to_pg
configs/prompts/         LLM 精细匹配 + 政策拆解 prompt 模板
configs/policy_sources.yaml  政策源配置（CSS 选择器驱动）
tests/                   37 个单测（conftest 自动 Mock 后端 + 单例隔离）
```

### 匹配引擎流程

```
用户画像 → ① 硬规则过滤（行业/地域/资质/年限等）
         → ② 向量召回（cosine 相似度 top_k=50）
         → ③ 取交集
         → ④ LLM 精细匹配（带 condition_analysis）
         → ⑤ 排序（score DESC, days_remaining ASC）
         → ⑥ 输出可解释结果
```

---

## 关键设计

1. **懒填写原则**：用户未填写的字段不阻塞匹配（规则过滤返回 True），只在 LLM 精细匹配时标记为「信息不足」。
2. **抽象工厂 + Mock 兜底**：所有外部服务（LLM/Embedding/VectorStore/Redis/爬虫/企业数据）统一 ABC → 工厂 → 单例，无 API Key 自动降级 Mock，离线可跑。
3. **LLM 批处理**：每次最多 5 个政策/请求，失败重试 1 次，仍失败则降级 Mock。
4. **可解释性**：每条匹配结果附带 `condition_analysis`，逐条标注条件是否满足（✓/✗/?）。
5. **Agent 依赖注入**：LangGraph 节点通过 `AgentDeps` dataclass 按请求注入，无全局可变状态。
6. **双数据库兼容**：PostgreSQL 生产 / SQLite fallback，自定义 JSONB/StringArray 类型自动降级。

---

## 已知限制

- 企查查真实 API 为占位（`MockEnterpriseData` 提供 5 家示例）
- 通知模块仅建表，无发送逻辑
- 4 个国家级部委（国务院/工信部/人社部/卫健委）因 JS 反爬暂未接入
