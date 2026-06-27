# AI+政策助手 - 进度报告

> 最后更新：2026-06-27 · 设计基线 `design_policy_assistant.md` v2.1 · 问题登记 `可优化项.md`
> 定位：福建省政府**政策匹配助手**——采集 → LLM 拆解 → 画像 → 规则∩向量召回 → LLM 精细匹配 → 可解释结果 + 对话 Agent。

---

## 一、总体状态

- ✅ 端到端业务闭环 + 对话 Agent 全链路跑通（真实 LLM `qwen3.6-plus` via autodl.art）
- ✅ Track A/B/C/D 全部完成；2026-06-24 全量验收通过（37 测试 + 真实栈 PG/Redis/Milvus + 真实 LLM 端到端 + 日志零报错）
- 入库 **27 条真实政策**；**76 单测全绿**
- 🛡️ **2026-06-27 爬虫标题校验加固**：根因修复「部分政策 title 落成纯日期」（可优化项 #3 / T11）——爬虫层三层加固：`is_valid_policy_title`（非空 / 非纯日期 / 长度≥4，复用 `_DATE_PATTERNS`）+ 列表 `<a title>` 属性 / 详情 `og:title`·`<title>` 挽回 + 落库前丢弃坏标题并 `skipped_invalid` 留痕（同步 schema + API 端点透传）。口径：源头丢弃、只做标题校验。+12 测试（76 全绿）。
- 🤖 **2026-06-26 对话 Agent 意图重构**：新增 `policy_eligibility`（单政策资格判定）意图——"我符合这条政策吗"不再误判为推荐一批，而是**列条件 → 逐条对比 → 结论 + 改进建议 + 缺信息追问**；前端传 policy_id 短路 LLM 分类（更准 + 省一次调用）；三路定位政策（前端ID > 问题抓名 > 对话历史）。64 单测全绿 + 真实 LLM 端到端（宁德时代判高企，5 条件全 ✅，98 分）。
- 🚀 **2026-06-25 匹配提速**：实时匹配**异步任务化 + SSE 流式**（防客户端断开丢结果 + 边算边看）+ LLM 批次大小/并发可调——宁德时代 12 候选：第 1 批 80→**60s**、总 102→**71s**；摸清 autodl 单请求 ~52s 固定延迟（配置调优地板），再降需 7c/7b 改架构。
- 🎯 **2026-06-25 7b 预计算离线匹配（整项完成）**：半夜 4AM 全量预算落库 + `GET /match/user/{id}` 查库秒回（<1s，vs 实时 ~70s）+ 实时算完同步落库 + **块4 增量刷新**（画像变更主动后台重算落库，`recalc_user` 复用）；顺带修 `daily_full_match` 缺 db 必崩、`profile_remind` 每小时崩溃两 bug。

---

## 二、模块完成度

| 模块 | 状态 | 说明 |
|------|------|------|
| 01 政策采集 | ⚠️ 10 源 | 6 福建省市 + 4 部委；4 JS 反爬部委未接入 |
| 02 LLM 拆解 | ✅ | 5 步 pipeline；批次并发 + 超时降级（T10）|
| 03 用户画像 | ✅ | 完整度权重精确匹配设计 §6.3 + 三类向量化 + 引导 |
| 04 AI 匹配 | ✅ | 规则∩向量召回 → LLM 精细 → 排序 → 建议；异步任务 + SSE；懒填写原则 |
| 07 通知 | ⚠️ 仅建表 | 表 + 定时写入已实现（profile_remind 崩溃已修）；缺读取/标记已读 API |
| 08 LangGraph Agent | ✅ | 5 意图（policy_qa/profile_match/policy_eligibility/profile_update/general）；前端 policy_id 短路 + 三路定位；缺 policy_compare + progress_query |
| 前端可视化 | ✅ | `app/static/`（Tailwind+Alpine CDN，零构建）4 视图 |
| 定时任务 | ✅ | APScheduler 4 任务 + lifespan 集成 |
| PG FTS | ✅ | tsvector + GIN(trgm+tsvector_ops) + trigger + L3 去重 |
| PG / Redis / Milvus | ✅ | 抽象就绪 + 自动降级；docker 验收通过 |
| 企查查真实 API | ❌ | `MockEnterpriseData` 占位 |

---

## 三、待办（详见 `可优化项.md`）

**✅ 最近完成**：
- **T9** LLM 精细匹配批次并发 + 超时降级（466s→120s，commit 62dc237）
- **T10** 实时匹配异步任务化 + SSE 流式（防断开 + 边算边看，commit fc796aa）
- **parser** 政策拆解批次并发 + 超时降级 + 修 scheduler parse 残留 bug（commit 73a2432）
- **7a** LLM 输出瘦身（去 match_level/recommendation，condition 5→2-3 字段）｜**7f** 批次大小+并发 `.env` 可调（默认 2/6）
- **#8** Embedding 升级真实 `BAAI/bge-m3`（硅基流动，1024 维，免费）
- 匹配结果卡片重构（蓝色标题 + 分数徽章 + 元数据行 + 仅未满足条件）
- **7b** 预计算离线匹配（整项，commit 60e8612 + 88584bf）：半夜全量预算落库 + 查库秒回 + 画像变更增量刷新
- **profile_remind** 修每小时整点崩溃（select 误用 + notification 主键缺失，commit 840d71d）
- **Agent 意图重构**：新增 `policy_eligibility` 单政策资格判定意图（条件逐条对比 + 结论 + 改进建议 + 追问）；前端 policy_id 短路 LLM 分类；三路定位政策；64 单测绿
- **T11** 爬虫标题校验加固（根因修复「title 落成纯日期」）：纯日期 / 空 / 过短标题落库前丢弃 + `<a title>` / `og:title` 挽回 + 抓取报告 `skipped_invalid` 留痕；+12 测试（76 全绿）

**⏳ 待办**：
| # | 优先级 | 待办 |
|---|--------|------|
| T12 | P1 | Windows 脚本统一 UTF-8（`sys.stdout.reconfigure`）|
| T13 | P2 | 企业/个人列表端点（GET 分页）|
| T14 | P2 | docker 启动文档 + 预检脚本 |
| 7c | — | 两阶段粗排（候选 12→5-8 再喂 LLM）|
| 7d/7e | — | 换模型 / 结果缓存 |

---

## 四、技术栈

**栈**：Python 3.12 + FastAPI + async SQLAlchemy 2.0 + PostgreSQL 16 / SQLite · LLM `qwen3.6-plus`（autodl.art，OpenAI 兼容）· Embedding `BAAI/bge-m3`（硅基流动，1024 维）· VectorStore：Milvus v2.4.0 / InMemory · Redis 7 · APScheduler · LangGraph。

**关键决策**：
1. **抽象层兜底**：LLM/Embedding/VectorStore/Redis/爬虫/企业数据 全部 ABC + 工厂 + 单例 + 自动降级 Mock；切换后端只改 `.env`。
2. **懒填写**：未填字段规则过滤返回 True 不阻塞，LLM 精细匹配标记「信息不足」降分。
3. **LLM 批处理**：批次大小/并发 `.env` 可调（默认 `LLM_BATCH_SIZE=2` / `LLM_BATCH_CONCURRENCY=6`），单批超时降级 Mock，容错 JSON 解析。
4. **实时匹配异步任务化**：POST `/match/realtime` 返 `task_id`（防断开丢结果）+ SSE `/match/stream` 逐批推送（边算边看）+ `/match/task` 轮询兜底；Redis 不可用退同步。
5. **Agent DI**：`AgentDeps` dataclass 按请求注入依赖，无全局可变状态。
6. **预计算离线匹配**：daily 4AM 全量预算落库 + `GET /match/user/{id}` 查库秒回 + 画像变更增量刷新（`recalc_user`/`trigger_recalc`，进程内 set 去重）；实时匹配仍兜底。

**依赖锁定**：`pymilvus==2.4.9` + `marshmallow<3.13` + `setuptools<75` + `langgraph<0.4` + `langchain-core>=0.3.49,<1.0.0`。

---

## 五、运行方式

```bash
cd E:\demo\scrapling
pip install -r requirements.txt

# 基础设施（先起 Docker Desktop 再 compose）
docker compose up -d                       # PG/Redis/Milvus/etcd/minio
alembic upgrade head                       # PG 建表

# 数据
python scripts/init_db.py                  # 建表（PG 走 alembic，SQLite 走 create_all）
python scripts/seed_data.py                # 种子数据（政策 + 画像 + 向量）
CRAWLER_BACKEND=httpx python scripts/run_crawler.py 5   # 采集
python scripts/run_parser.py 30            # 拆解
python scripts/run_demo.py                 # 匹配 Demo

# 服务 / 测试
uvicorn app.main:app --reload --port 8000  # 浏览器开 http://localhost:8000/ 即前端
python -m pytest tests/ -v                 # 76 个用例
```

> 注：生产部署不用 `--reload`（仅开发用）。

---

## 六、文件结构

```
scrapling/
├── app/
│   ├── api/{deps.py, v1/}        # 路由：users/enterprises/individuals/policies/matches/profile/crawler/parser/chat
│   ├── core/                     # 抽象层：database/llm_client/embedding_client/vector_store/redis_client/enterprise_data_service/exceptions
│   ├── models/                   # ORM 7 表
│   ├── schemas/                  # Pydantic v2（含 chat + match 异步任务）
│   ├── services/{crawler,parser,profile,matcher}/   # 模块 01-04
│   ├── agent/                    # 模块08 LangGraph（state/prompts/tools/memory/graph）
│   ├── scheduler/                # APScheduler（daily_crawl/parse/match/profile_remind）
│   ├── static/                   # 前端（index.html/app.js/styles.css）
│   ├── utils/                    # id_gen / region_util
│   ├── config.py / main.py
├── tests/                        # conftest + 7 测试文件
├── configs/{prompts/, policy_sources.yaml}
├── migrations/                   # Alembic（0001_initial + 0002_fts）
├── scripts/                      # init_db/seed_data/run_demo/run_crawler/run_parser/migrate_sqlite_to_pg
├── docker-compose.yml
├── alembic.ini · design_policy_assistant.md · README.md · CLAUDE.md · requirements.txt · 可优化项.md · progress.md
└── policy_assistant.db           # SQLite fallback
```
