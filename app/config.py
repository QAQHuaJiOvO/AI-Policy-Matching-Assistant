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

    # ---- LLM（DashScope qwen-plus）----
    LLM_BACKEND: str = "openai_compatible"  # openai_compatible / mock
    LLM_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "qwen-plus"
    # 精细匹配调优（批次并发 + 单批超时降级）
    LLM_BATCH_CONCURRENCY: int = 4  # 批次并发数；1=等价串行（实测 autodl concurrency=4 最优：466s→120s）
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
    ENTERPRISE_DATA_BACKEND: str = "mock"  # mock / qichacha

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

    # ---- API ----
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局配置单例"""
    return Settings()


# 模块级常量，避免重复读取
settings = get_settings()
