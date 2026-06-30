"""全局配置管理（pydantic-settings）

通过 .env 文件或环境变量加载配置，所有可配置项集中在此。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- 数据库 ----
    # PG（推荐）: postgresql+asyncpg://postgres:postgres@localhost:5432/policy_assistant
    # SQLite（fallback）: sqlite+aiosqlite:///./policy_assistant.db
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/policy_assistant"

    # ---- Redis（对话历史 + 通用缓存）----
    REDIS_URL: str = "redis://localhost:6379/0"
    CACHE_BACKEND: str = "redis"  # redis / memory

    # ---- Milvus ----
    MILVUS_HOST: str = "localhost"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION_PREFIX: str = "policy_assistant_"
    # 启动连接重试：docker compose 同时拉起 app 与 Milvus，app 可能先于 Milvus 就绪；
    # 一次失败就降级 InMemory 会让整个进程向量召回恒为 0（且单例不再重连）。
    # 此处给连接窗口加缓冲，避免瞬时竞态导致永久降级。
    MILVUS_CONNECT_RETRIES: int = 3  # 含首次的尝试次数
    MILVUS_CONNECT_RETRY_INTERVAL: float = 2.0  # 重试间隔（秒）

    # ---- LLM（DashScope qwen-plus）----
    LLM_BACKEND: str = "openai_compatible"  # openai_compatible / mock
    LLM_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "qwen-plus"
    # Qwen3 思考模式（thinking）开关。默认 False（关）：思考会先输出 <think>...</think>，
    # 拖慢响应且污染 JSON 解析（_parse_json 的 find("{") 会误命中 think 块内的花括号）。
    # 设 True 显式开启。仅对 hybrid thinking 模型（如 qwen3.6-plus）生效。
    LLM_ENABLE_THINKING: bool = False
    # 精细匹配调优（批次大小 + 并发 + 单批超时降级）
    # LLM_BATCH_SIZE：每批送 LLM 的政策条数。越小→单批输出 token 越少→单批越快，
    #   第一批结果越早冒出（边算边看体感）；2=实测首批 ~30-40s（5 条时 ~80s）。
    # LLM_BATCH_CONCURRENCY：批次并发数；≥候选/批数 时全并发不排队；1=等价串行。
    #   autodl 对高并发可能限速（429→自动降级 Mock），实测不行调回 5。
    LLM_BATCH_SIZE: int = 2
    LLM_BATCH_CONCURRENCY: int = 6
    LLM_BATCH_TIMEOUT: float = 180.0  # 单批 LLM 调用超时（秒），超时降级 Mock

    # ---- Embedding（DashScope text-embedding-v3, 1024 维）----
    EMBEDDING_BACKEND: str = "openai_compatible"  # openai_compatible / mock
    EMBEDDING_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = "text-embedding-v3"
    EMBEDDING_DIM: int = 1024

    # ---- 向量存储 ----
    VECTOR_STORE_BACKEND: str = "milvus"  # milvus / in_memory

    # ---- 企业数据源 ----
    # mock：内置 5 家示例企业；bocha：博查 AI 搜索（需 BOCHA_API_KEY，拉取真实工商信息）；
    # qichacha：占位骨架（未实现）
    ENTERPRISE_DATA_BACKEND: str = "mock"  # mock / bocha / qichacha
    BOCHA_API_KEY: str = ""  # 博查 AI 开放平台 API Key（https://open.bocha.cn）
    BOCHA_BASE_URL: str = "https://api.bocha.cn"
    # 博查 ai-search 单次查询超时（秒）：含网络往返 + 博查侧大模型 answer 生成，给足缓冲
    BOCHA_SEARCH_TIMEOUT: float = 30.0

    # ---- 爬虫 ----
    CRAWLER_BACKEND: str = "httpx"  # httpx / mock
    CRAWLER_USER_AGENT: str = (
        "Mozilla/5.0 (AI-Policy-Assistant crawler; +contact:admin@example.com)"
    )
    CRAWLER_HTTP_TIMEOUT: float = 20.0
    CRAWLER_REQUEST_DELAY: float = 0.5  # 每条详情页之间间隔（秒）
    CRAWLER_MAX_DETAIL_PER_SOURCE: int = 20  # 单源每次最多抓详情数
    CRAWLER_SOURCES_FILE: str = "configs/policy_sources.yaml"

    # ---- 调度（APScheduler）----
    SCHEDULER_ENABLED: bool = True

    # ---- Agent ----
    AGENT_FALLBACK_TO_MOCK: bool = True  # LLM 不可用时是否使用规则兜底
    # 资格判定（policy_eligibility）结果缓存 TTL（秒）。同一画像+同一政策在 TTL 内复用首次
    # 判定，规避 LLM 随机性导致的「问两次结论不一致」（如就业状态一次满足一次不满足）。
    # 画像关键字段变化 → 指纹变化 → 自动失效。Redis 不可用时退化为每次重算（不阻塞）。
    ELIGIBILITY_CACHE_TTL: int = 3600

    # ---- API ----
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000

    # ---- 鉴权（JWT）----
    # JWT_SECRET：HS256 签名密钥。默认值仅供本地开发，生产必须在 .env 覆盖为长随机串
    # （启动时若仍为默认值仅打印 warning，不阻塞启动，照 Redis 探活「失败不阻塞」语义）。
    JWT_SECRET: str = "CHANGE_ME_IN_PRODUCTION_PLEASE_USE_A_LONG_RANDOM_STRING"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # access token 有效期（分钟），短期
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # refresh token 有效期（天），长期，存 Redis
    PASSWORD_MIN_LENGTH: int = 8

    # ---- 日志 ----
    LOG_LEVEL: str = "INFO"

    # ---- 便捷属性 ----
    @property
    def llm_available(self) -> bool:
        """LLM API Key 是否已配置"""
        return bool(self.LLM_API_KEY and self.LLM_API_KEY.strip())

    @property
    def embedding_available(self) -> bool:
        """Embedding API Key 是否已配置"""
        return bool(self.EMBEDDING_API_KEY and self.EMBEDDING_API_KEY.strip())

    @property
    def bocha_available(self) -> bool:
        """博查 API Key 是否已配置"""
        return bool(self.BOCHA_API_KEY and self.BOCHA_API_KEY.strip())

    @property
    def use_mock_llm(self) -> bool:
        return self.LLM_BACKEND == "mock" or not self.llm_available

    @property
    def use_mock_embedding(self) -> bool:
        return self.EMBEDDING_BACKEND == "mock" or not self.embedding_available

    @property
    def is_postgres(self) -> bool:
        """当前主库是否为 PostgreSQL"""
        return self.DATABASE_URL.startswith("postgresql")

    @property
    def use_redis_cache(self) -> bool:
        return self.CACHE_BACKEND == "redis"

    @property
    def jwt_secret_insecure(self) -> bool:
        """JWT_SECRET 是否仍为默认不安全值（供启动告警，不阻塞）"""
        return self.JWT_SECRET.startswith("CHANGE_ME")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局配置单例"""
    return Settings()


# 模块级常量，避免重复读取
settings = get_settings()
