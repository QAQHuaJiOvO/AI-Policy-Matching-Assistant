# AI+政策助手 - 进度报告

> 最后更新：2026-06-24 · 基准设计文档：`design_policy_assistant.md` v2.1
> 2026-06-24 全量验收通过（37 测试 + 真实栈 + 真实 LLM 端到端），复盘新增待办 T9–T14（详见 `可优化项.md`）。
> 定位：福建省政府**政策匹配助手**——政策采集 → LLM 拆解 → 企业/个人画像 → 规则过滤 ∩ 向量召回 → LLM 精细匹配 → 可解释结果 + 对话 Agent。

---

## 一、总体状态

**端到端业务闭环 + 对话 Agent 均已完成**：

- 政策采集 → 拆解 → 画像 → 匹配 → 可解释输出：✅ 全链路跑通（真实 LLM `qwen3.6-plus`）
- 对话 Agent（模块08 LangGraph）：✅ 6 节点对话图 + chat API
- 累计入库 **27 条真实政策**（首轮 23 + 校准轮 4）
- 测试：**37 个单测全绿**（`pytest tests/`）
- Track A ✅ / Track B ✅ / Track C ✅ / Track D ✅（**全部完成**）
- **2026-06-24 全量验收**：37 测试全绿 + 5 容器健康（PG/Redis/Milvus/etcd/minio）+ 真实 LLM 端到端匹配（17 候选，466s 出结果，6 高匹配）+ 日志监测 ~40 分钟零报错 ✅

---

## 二、模块完成度

| 模块 | 状态 | 说明 |
|------|------|------|
| 01 政策采集 | ⚠️ 10 源 | 6 福建省市 + 4 国家级（科技部/财政部/住建部/教育部）；4 JS 反爬部委未接入 |
| 02 LLM 拆解 | ✅ | `app/services/parser/` 5 步 pipeline 完整 |
| 03 用户画像 | ✅ | 完整度权重精确匹配设计 §6.3 + 三类向量化 + 引导 |
| 04 AI 匹配 | ✅ | 规则过滤 ∩ 向量召回 → LLM 精细 → 排序 → 建议；懒填写原则 |
| 07 通知 | ⚠️ 仅建表 | 表 + 定时写入已实现；缺少读取/标记已读 API |
| 08 LangGraph Agent | ✅ | 4 意图（policy_qa/profile_match/profile_update/general）；缺 policy_compare + progress_query |
| 前端可视化 | ✅ | `app/static/`（Tailwind+Alpine CDN，零构建）4 视图 |
| 定时任务 | ✅ | APScheduler 4 任务 + lifespan 集成 |
| PG FTS | ✅ | tsvector + GIN(trgm+tsvector_ops) + trigger + L3 去重 |
| Milvus / PG / Redis | ✅ | 抽象就绪 + 自动降级；docker 验收通过 |
| 企查查真实 API | ❌ | `MockEnterpriseData` 占位 |

---

## 三、设计文档核对差异（2026-06-23 对照 v2.1）

> 以 `design_policy_assistant.md` 为权威基线，逐章节核对实际实现。

### ✅ 完全一致（~85%）

| 章节 | 内容 |
|------|------|
| §9 数据库 6 表 | 全部字段一致；索引基本完整 |
| §5 拆解 Pipeline | 5 步完整（预处理→LLM提取→校验→向量化→FTS索引） |
| §6.3 完整度权重 | 企业/个人权重表精确匹配 |
| §7.2-7.3 规则过滤 | 企业 5 条 + 个人 10 条规则齐全，含懒填写 |
| §8.9 对话记忆 | Redis TTL 7 天 + InMemory 兜底 |
| §8.3 AgentState | 8 字段一致，额外增 session_id/intent_confidence/answer |
| §10 核心 API | 17/21 端点已实现 |

### ⚠️ 有差异

| # | 章节 | 设计 | 实际 | 影响 |
|---|------|------|------|------|
| D1 | §4.1 数据源 | 8 国家级部委 | 4/8（国务院/工信部/人社部/卫健委 JS 反爬） | 采集覆盖 |
| D2 | §4.4 去重阈值 | similarity > 0.9 | similarity > 0.3 | 可能误杀 |
| D3 | §9 FTS 语言 | `pg_catalog.chinese` | `simple`（无需 zhparser 扩展） | 中文分词质量 |
| D4 | §8.4 意图分类 | 6 意图 | 4 意图（缺 policy_compare / progress_query） | 对话能力 |
| D5 | §10 API | `POST /policies/qa` 独立端点 | 被 chat Agent policy_qa 意图替代 | 功能等价 |
| D6 | §9 索引 | match_results 分数降序、enterprises 地址区域 | 未建 | 查询性能 |
| D7 | §9 默认值 | parse_status 默认 `pending` | 默认 `parsed` | 语义差异 |
| D8 | §2.2 技术选型 | 拆解 Qwen-Plus / 匹配 DeepSeek-V3 | 统一 Qwen-Plus | 模型分工 |
| D9 | §10.1 代码结构 | 13 个文件名、nodes/ 子目录、.yaml prompt | 实际重命名+平铺 | 纯文档差异 |

### ➕ 实现优于设计

- §7.3 个人规则增加婚姻状况检查
- notifications 表增加 `updated_at`（TimestampMixin）
- match_results 表增加 `user_type`（优化查询）
- 新增 crawler/parser API 端点、`DELETE chat history`

---

## 四、待办事项

### P0 — 功能缺失（影响用户可感知功能）

| # | 待办 | 对应差异 | 说明 |
|---|------|----------|------|
| T1 | 通知读取 API | §10 缺失 | `GET /api/v1/notifications` + `PUT /{id}/read`；表和写入已实现 |
| T2 | 补全 Agent 意图 | D4 | 新增 `policy_compare`（政策对比）+ `progress_query`（进度查询）意图路由+处理节点 |
| T3 | Playwright 爬虫 | D1 | 实现 `PlaywrightCrawlerBackend`，接入国务院/工信部/人社部/卫健委 |

### P1 — 质量优化（影响搜索/匹配精度）

| # | 待办 | 对应差异 | 说明 |
|---|------|----------|------|
| T4 | L3 去重阈值校准 | D2 | 0.3→0.9（或按实测数据调优），避免误杀不相关政策 |
| T5 | FTS 中文分词 | D3 | 评估 `zhparser` 扩展可行性，或保持 `simple` + trigram 兜底 |
| T6 | 补建索引 | D6 | `match_results(match_score DESC)` + `enterprises(LEFT(reg_address,10))` + `notifications(status)` |

### P2 — 文档同步（不影响功能）

| # | 待办 | 对应差异 | 说明 |
|---|------|----------|------|
| T7 | 设计文档代码结构同步 | D9 | §10.1 文件名、目录结构、prompt 扩展名对齐实际实现 |
| T8 | FTS 触发器语言说明 | D3 | 设计文档明确 `simple` 的选择原因（无需额外扩展） |

### 2026-06-24 验收实测新增（T9–T14）

> 来源：2026-06-24 全量验收复盘实测的卡顿/阻塞，含【现象/根因/优化方案/优先级】，详见 `可优化项.md`。

| # | 优先级 | 待办 | 根因 | 优化方案 |
|---|--------|------|------|----------|
| ~~T9~~ ✅ | ~~P0~~ | ~~LLM 精细匹配加超时 + 并发保护~~ **2026-06-24 完成** | 已实现：批次 `asyncio.gather`+`Semaphore` 并发 + 单批 `asyncio.wait_for` 超时降级 | 实测 autodl（17 候选）：串行 466s → 并发2 233.6s → **并发4 120.4s（提速 3.9×，Top5 质量无降级）**；默认 `LLM_BATCH_CONCURRENCY=4`、`LLM_BATCH_TIMEOUT=180` |
| T10 | P0 | 匹配任务异步化（防客户端断开丢结果） | 长任务绑定单次 HTTP 请求周期，curl/前端断开 → uvicorn 取消 async task，候选全丢（日志停在最后一批 `httpx 200`） | `POST /match` 返 `task_id` + `GET /match/{task_id}` 轮询，结果落 PG/Redis；或 SSE 流式按批推送 |
| T11 | P1 | 爬虫/解析 title 落成纯日期 | 部分 title 选择器抓到日期节点 / 解析未校验 | title 选择器加固 + 解析后校验（非空 / 非纯日期 / 长度阈值），异常标记人工复核 |
| T12 | P1 | Windows 脚本统一 UTF-8 | 控制台默认 GBK，`print` 中文或 `✓` 报 `UnicodeEncodeError` | `scripts/` 开头统一 `sys.stdout.reconfigure(encoding='utf-8')`（run_demo 已做，其余补齐） |
| T13 | P2 | 企业/个人列表端点 | `GET /api/v1/enterprises` → 405（仅 POST 创建 + GET by id） | 补 GET 列表（分页），便于前端「数据概况/政策库」展示与验收遍历 |
| T14 | P2 | docker 启动文档 + 预检 | Docker Desktop 不自动起，每次验收/开发需手动拉起 daemon | CLAUDE.md/README 补「先起 Docker Desktop 再 compose up」；可选预检脚本探活 daemon 再起容器 |

> **优先级建议**：T9 ✅ 已完成（466s→120s）；下一步 T10（匹配异步化，防客户端断开丢结果）+ T11（数据质量）→ T12/T13/T14 按需。

---

## 五、代码规模

> 口径：Python 源文件不含 `__init__.py`；行数 `wc -l` 实测（2026-06-22）。

| 模块 | 文件 | 行数 |
|------|----:|----:|
| `app/core/` | 7 | 1,707 |
| `app/services/` | 28 | ~4,770 |
| `app/agent/` | 5 | 1,054 |
| `app/api/` | 11 | ~1,060 |
| `app/schemas/` | 9 | 507 |
| `app/models/` | 7 | 426 |
| `app/scheduler/` | 5 | ~400 |
| `app/utils/` + 顶层 | 4 | ~480 |
| **`app/` 合计** | **~76** | **~10,400** |
| `tests/` | 7 | 775 |
| `scripts/` | 6 | ~1,800 |

数据库：PG（Track A 默认）／ SQLite fallback，7 张表。

---

## 六、技术栈

**栈**：Python 3.12 + FastAPI + async SQLAlchemy 2.0 + PostgreSQL 16 / SQLite · LLM `qwen3.6-plus`（autodl.art，OpenAI 兼容）· Embedding：Mock(1024维) / DashScope `text-embedding-v3` · VectorStore：Milvus v2.4.0 / InMemory · Redis 7 · APScheduler · LangGraph。

**关键决策**：
1. **抽象层兜底**：LLM/Embedding/VectorStore/Redis/爬虫/企业数据 全部 ABC + 工厂 + 单例 + 自动降级 Mock。
2. **懒填写**：未填字段规则过滤返回 True 不阻塞，LLM 精细匹配标记「信息不足」降分。
3. **LLM 批处理**：`LLMFineMatcher` 每批 5 个，`response_format` 不支持时降级 + 容错 JSON 解析。
4. **Agent DI**：`AgentDeps` dataclass 按请求注入依赖，无全局可变状态。

---

## 七、运行方式

```bash
cd E:\demo\scrapling
pip install -r requirements.txt

# 全链路
python scripts/init_db.py                                    # 建表
python scripts/seed_data.py                                   # 种子数据
CRAWLER_BACKEND=httpx python scripts/run_crawler.py 5         # 采集
python scripts/run_parser.py 30                                # 拆解
python scripts/run_demo.py                                     # 匹配 Demo

# 基础设施
docker compose up -d                                          # PG/Redis/Milvus
alembic upgrade head                                          # 迁移

# 测试
python -m pytest tests/ -v                                     # 37 个用例

# 服务
uvicorn app.main:app --reload --port 8000                     # http://localhost:8000/docs
```

---

## 八、Bug 修复史（14 项）

| # | 位置 | 问题 | 修复 |
|---|------|------|------|
| 1 | profile_service | `ind_id` NameError | 修正变量名 |
| 2 | region_util | 省级码 `"35"` → `"350000"` | 0 填充修正 |
| 3 | http_crawler | `apparent_encoding`（httpx 无此 API） | 改 `charset_encoding` |
| 4 | http_crawler | `urljoin` base 优先级反 | base 改 `list_url or base_url` |
| 5 | main.py | 未探活 Redis → 误降级内存 | lifespan 补 `get_redis()` |
| 6 | 依赖 | langgraph 顶 langchain-core 至 1.x | 重装 `langgraph<0.4 + langchain-core 0.3.86` |
| 7 | vector_store | `_resolve_entity` 不认 `*_vectors` 命名 | 三套命名统一解析 |
| 8 | migrate 脚本 | `ProfileVectorizer()` 缺参 | 补构造参数 |
| 9 | migrate 脚本 | `vectorize_policy` 参数错位 | 改 ORM 查询 |
| 10 | vector_store | `upsert` Milvus 非空字段插 None | 加 `_field_default` 类型默认值 |
| 11 | alembic.ini | 中文注释 GBK 编码错误 | 改纯英文 |
| 12 | migrate 脚本 | asyncpg 类型不匹配一连串 | 重写为 psycopg2 |
| 13 | scheduler/match.py | `from __future__ annotations` 漏 import → SyntaxError | 补 import |
| 14 | scheduler/match.py | `matched_count` 字段名不符 → 恒为 0 | 改 `total` |

---

## 九、Track 验收记录（2026-06-23）

| Track | 内容 | 结果 |
|-------|------|------|
| A | PG+Redis+Milvus 基础设施 + 迁移 | ✅ 7/7 |
| B | LangGraph Agent 6 节点图 | ✅ 含在 37 测试 |
| C | APScheduler + PG FTS + L3 去重 | ✅ 5/5 |
| D | 前端零构建 + main.py 挂载 | ✅ 6/6 |
| 2026-06-24 全量验收 | 测试 + 真实栈 + 真实 LLM 端到端 | ✅ 37 测试全绿 / 5 容器健康 / 17 候选真实匹配（466s） / 日志零报错 |

依赖锁定：`pymilvus==2.4.9` + `marshmallow<3.13` + `setuptools<75` + `langgraph<0.4` + `langchain-core>=0.3.49,<1.0.0`。

---

## 十、文件结构

```
scrapling/
├── app/
│   ├── api/{deps.py, v1/}        # 路由：users/enterprises/individuals/policies/matches/profile/crawler/parser/chat
│   ├── core/                     # 抽象层：database/llm_client/embedding_client/vector_store/redis_client/enterprise_data_service/exceptions
│   ├── models/                   # ORM 7 表
│   ├── schemas/                  # Pydantic（含 chat）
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
├── alembic.ini · design_policy_assistant.md · README.md · CLAUDE.md · requirements.txt
└── policy_assistant.db           # SQLite fallback
```
