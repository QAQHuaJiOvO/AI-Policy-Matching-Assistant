# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working in this repository.

## 项目概述

福建省政府**政策匹配助手**。核心流程：政策采集 → LLM 拆解 → 企业/个人画像 → 规则过滤 ∩ 向量召回 → LLM 精细匹配 → 可解释结果 + 对话 Agent。

**语言约定**：代码注释、docstring、提交信息使用**中文**。技术标识符和错误消息可用英文。

## 架构

### 抽象工厂模式（所有外部依赖统一模式）

所有外部服务均采用 ABC → 具体实现 → 单例工厂函数，无 API Key 时自动降级 Mock：

- `app/core/llm_client.py` → `get_llm_client()` → `OpenAICompatibleClient` / `MockLLMClient`
- `app/core/embedding_client.py` → `get_embedding_client()` → `OpenAICompatibleEmbedding` / `MockEmbeddingClient`
- `app/core/vector_store.py` → `get_vector_store()` → `MilvusVectorStore` / `InMemoryVectorStore`
- `app/core/redis_client.py` → `get_redis()` → 异步单例 + InMemory 兜底
- `app/core/enterprise_data_service.py` → `get_enterprise_data_service()`

**切换后端只需改 `.env`**，无需改代码。`app/config.py`（pydantic-settings，`@lru_cache` 单例）读取所有 `*_BACKEND` 环境变量，提供 `is_postgres`/`use_redis_cache`/`llm_available` 等便捷属性。

### 数据库

双数据库支持：PostgreSQL（生产，Track A）和 SQLite（fallback）。使用 async SQLAlchemy 2.0 的 `Mapped`/`mapped_column` 风格。

- 自定义类型在 `app/models/base.py`：`JSONB`（PG 原生，SQLite 降级 JSON）、`StringArray`（PG ARRAY，SQLite 降级 JSON）
- 所有模型继承 `TimestampMixin`，自动维护 `created_at`/`updated_at`
- `app/core/database.py`：`init_db()` 优先 Alembic（PG），降级 `metadata.create_all`（SQLite），PG 环境自动启用 `pg_trgm` 扩展
- Alembic 迁移在 `migrations/` 目录，`env.py` 从 settings 动态读取 `DATABASE_URL`；SQLite 用 `render_as_batch` 模式

### 应用生命周期（`app/main.py` lifespan）

启动顺序：`init_db()` → 预热 VectorStore/LLM/Embedding 单例 → Redis 探活（失败不阻塞）→ `init_scheduler()`。

### 匹配管道（`app/services/matcher/match_pipeline.py`）

多阶段：加载活跃政策 → 硬规则过滤 → 向量召回（top_k=50）→ 取交集（<3 条时退回规则集）→ LLM 精细匹配（每批 5 条，含重试 + Mock 降级 + JSON 容错解析）→ 排序（score DESC, days_remaining ASC）→ 建议生成。

**核心原则「懒填写」**：用户画像缺失字段在规则过滤阶段不阻塞（返回 True），仅在 LLM 精细匹配标记「信息不足」并降分。

### LangGraph Agent（`app/agent/`）

7 节点对话图：`intent_router → {policy_qa | profile_match | policy_eligibility | profile_extractor → profile_update} → response → END`。

5 个意图：
- `policy_qa`：政策咨询（问内容/流程/条件本身）
- `profile_match`：开放式匹配（推荐一批，未指代某条具体政策）
- `policy_eligibility`：单政策资格判定——针对某条具体政策「列条件 → 逐条对比 → 结论 + 改进建议 + 信息不足追问」。前端传 `policy_id` 时意图短路（跳过 LLM 分类，更可靠且省一次调用）；三路定位政策（前端ID > 问题抓名 > 对话历史）；复用 `LLMFineMatcher` 单条精细匹配的 `condition_analysis`
- `profile_update`：更新画像
- `general`：闲聊兜底

通过 `AgentDeps` dataclass 按请求注入依赖（闭包绑定，无全局可变状态）。LLM 失败时降级为规则兜底。

### 定时任务（`app/scheduler/`，Track C）

APScheduler AsyncIOScheduler，4 个 cron job：`daily_crawl` 2AM / `parse_pending` 3AM / `daily_match` 4AM / `profile_remind` 每小时。由 `SCHEDULER_ENABLED` 环境变量控制。

### 鉴权（`app/api/v1/auth.py` + `app/services/auth_service.py` + `app/core/security.py`）

手机号/邮箱 + 密码注册登录，JWT access + refresh + Redis 黑名单（支持登出/续期）。

- **密码**：bcrypt 直连（`app/core/security.py`，rounds=12，不用 passlib 避免 bcrypt 4.x 兼容告警）。
- **JWT**：PyJWT HS256，claims `{sub, jti, type, exp, iat}`；access 60min / refresh 7d。
- **Redis 三档降级**：access 黑名单**弱依赖**（Redis 挂→放行+warning）、refresh **强依赖**（挂→401，防登出后复活）、logout 挂→warning 返成功。
- **写接口保护**：`POST/PUT /enterprises|individuals`、`POST /crawler|parser/run` 经 `get_current_user`（`HTTPBearer`，`app/api/deps.py`）；PUT 加归属校验（403）。读接口（列表/查询/匹配/对话）开放。
- **匿名试用**：匹配/对话 `user_id` 留空即匿名——match 不落库（`persist_results` 仅 user_id 非空调）；chat 不写历史、由前端 `history` 维持上下文，Agent 画像类意图遇空 user_id 自动降级（`resolve_entity` 返 None → "还没有画像档案"）。前端 sessionStorage 缓存匿名最新一条匹配/对话，登录后经 `POST /auth/import-anonymous` 归档。
- **旧入口**：`POST /users/register` 已废弃（410，引导 `/auth/register`，避免无密码僵尸用户）；`GET /users/me` 保留（前端 chat 载入用，裸 query）。
- 端点全在 `/api/v1/auth`：`register / login / refresh / logout / me / import-anonymous`。User 表新增 `email`/`password_hash` 列 + phone/email 部分唯一索引（迁移 `0003`）。

### 前端（`app/static/`，Track D）

零构建单页应用（Tailwind CDN + Alpine.js CDN），4 视图：政策匹配 / 政策库 / 智能助手 / 数据概况。`main.py` 挂载 `/static`，`GET /` 渲染 HTML，原根 JSON 迁至 `/info`。

### 爬虫配置（`configs/policy_sources.yaml`）

CSS 选择器驱动，按 Tier 分级。11 个源（7 个福建省市 + 4 个国家级部委 `enabled=true`）。`requires_js=true` 的源被 httpx 跳过。国家级部委详情页多用 `div.TRS_Editor`（TRS CMS 通用），部分用 `div[class*="content"]`（属性包含匹配）。

### LLM Prompt 模板（`configs/prompts/`）

4 个模板：`llm_fine_match_enterprise.txt` / `llm_fine_match_individual.txt`（精细匹配，要求结构化 JSON 输出含 condition_analysis）+ `policy_parse_enterprise.txt` / `policy_parse_individual.txt`（政策拆解）。

### ID 生成

`app/utils/id_gen.py` 提供 `gen_policy_id()`、`gen_user_id()` 等函数，前缀 `pol_`/`usr_`/`ent_`/`ind_` + 时间戳+随机后缀。

## 常用命令

```bash
# 数据库
python scripts/init_db.py                    # Alembic (PG) 或 create_all (SQLite)
DATABASE_URL="postgresql+asyncpg://..." alembic upgrade head  # 显式指定 PG 目标

# 数据
python scripts/seed_data.py                   # 种子数据（政策 + 画像 + 向量）
python scripts/migrate_sqlite_to_pg.py        # SQLite → PG 迁移（psycopg2）
python scripts/migrate_sqlite_to_pg.py --dry-run --skip-vectors  # 仅统计

# 业务管道
CRAWLER_BACKEND=httpx python scripts/run_crawler.py 5    # 每源采集 5 页
python scripts/run_parser.py 30                         # LLM 拆解政策
LLM_BACKEND=mock python scripts/run_demo.py               # Mock LLM 下跑 Demo

# Docker（Track A 基础设施）
docker compose up -d                                   # 启动 PG/Redis/Milvus/etcd/minio
docker compose down                                    # 停止全部

# 服务
uvicorn app.main:app --reload --port 8000              # API 服务 → http://localhost:8000/docs
                                                       # 浏览器开 http://localhost:8000/ 即前端

# 测试
python -m pytest tests/ -v                              # 全部 37 个用例
python -m pytest tests/test_agent_intent.py -v           # 单个测试文件
```

## 环境变量（`.env`）

各后端通过 `*_BACKEND` 环境变量切换：
- `DATABASE_URL` — `sqlite+aiosqlite:///./policy_assistant.db` 或 `postgresql+asyncpg://...`
- `LLM_BACKEND` — `openai_compatible` 或 `mock`
- `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`
- `EMBEDDING_BACKEND` — `openai_compatible` 或 `mock`（autodl.art 不支持 embedding API）
- `VECTOR_STORE_BACKEND` — `milvus` 或 `in_memory`
- `CACHE_BACKEND` — `redis` 或 `in_memory`
- `CRAWLER_BACKEND` — `httpx` 或 `mock`
- `SCHEDULER_ENABLED` — `true`/`false`（控制 APScheduler 定时任务）
- `AGENT_FALLBACK_TO_MOCK` — `true`/`false`（Agent LLM 失败时是否降级 Mock）
- `JWT_SECRET` / `JWT_ALGORITHM` / `ACCESS_TOKEN_EXPIRE_MINUTES` / `REFRESH_TOKEN_EXPIRE_DAYS` / `PASSWORD_MIN_LENGTH` — 鉴权；`JWT_SECRET` 默认值仅供开发（启动 warning 不阻塞）

## 关键约定

- **Pydantic v2** 用于所有 schema（`app/schemas/`）
- **全链路异步**：数据库、Redis、HTTP 客户端均使用 async
- **Milvus collections**：3 个实体（`policy`/`enterprise`/`individual`），HNSW + COSINE 索引，命名通过 `_resolve_entity()` 统一解析（支持 `*_vectors` 后缀 / 短名 / `policy_assistant_*` 前缀）
- **测试隔离**：`conftest.py` 的 `reset_singletons()` autouse fixture 在每个用例前后重置全局单例；`asyncio_mode = auto`

## 工作约束（必须遵守）

1. **先列计划，批准再动手。** 开始任何任务前，先列出执行步骤并等待明确批准。计划未经确认，不得开始实施。
2. **改之前先读文件。** 编辑任何文件之前，必须先读一遍当前内容。
3. **别重复造轮子。** 尽量缩小改动范围，优先复用项目已有的抽象和函数，绝对禁止将代码重新穿透多层调用链实现一遍。
4. **不确定先说，不要猜。** 如果没有可参考的先例，停下来问，不要自己发明需求，那是人类的工作。
5. **中途转向，先问再动。** 实施可能影响用户的改动前，先确认方案。如果范围发生变化，重新制定计划。
6. **计划外的问题先报告。** 遇到与当前任务无关的废弃代码或可疑行为，说出来，严禁自己动手。
7. **改了什么必须汇报。** 提交之前，把完整的改动差异展示给用户，并获得明确批准。
8. **没跑过测试不算完成。** 在宣布实现就绪前，针对改动的包跑一遍能覆盖 lint、类型检查和测试失败的最小验证。
9. **生产级代码标准。** 一切代码以可落地、实际生产项目为准：完善的错误处理与日志、资源/生命周期管理、类型注解、并发安全、合理抽象，不偷工减料、不留 TODO 悬念。
10. **汇报用大白话。** 所有改动的汇报以「刚入门、基本都不会」的水准回复：通俗易懂、少堆术语，讲清楚改了什么、为什么这么改、怎么验证有没有生效。

## 依赖锁定

- `pymilvus==2.4.9` + `marshmallow<3.13`：与 Milvus 服务端 v2.4.0 兼容（新版 pymilvus 移除了 `_CollectionSchema`）
- `setuptools<75`：Python 3.12 需要 `pkg_resources`
- `langgraph<0.4` + `langchain-core>=0.3.49,<1.0.0`：锁定版本避免破坏其他包
