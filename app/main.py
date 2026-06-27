"""FastAPI 应用入口

对应文档 10.4。
lifespan 在启动时初始化数据库 + 预热 VectorStore。
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.config import settings
from app.core.database import init_db

# 日志配置
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期"""
    logger.info("=== AI+政策助手 启动 ===")

    # 1. 初始化数据库
    await init_db()
    logger.info("数据库初始化完成")

    # 2. 预热向量存储（触发单例创建）
    from app.core.vector_store import get_vector_store
    from app.core.llm_client import get_llm_client
    from app.core.embedding_client import get_embedding_client

    vs = get_vector_store()
    llm = get_llm_client()
    emb = get_embedding_client()
    logger.info(
        "服务就绪: VectorStore=%s, LLM=%s, Embedding=%s",
        vs.backend_name,
        llm.backend_name,
        emb.backend_name,
    )

    # 3. 预热 Redis（对话历史依赖；探活失败不阻塞启动）
    from app.core.redis_client import get_redis, is_redis_available

    await get_redis()
    logger.info("Redis 可用: %s", is_redis_available())

    # 3.1 鉴权密钥安全告警（仍用默认值时 warning，不阻塞启动）
    if settings.jwt_secret_insecure:
        logger.warning(
            "JWT_SECRET 仍为默认不安全值，请在 .env 设置长随机串后再用于生产！"
        )

    # 4. 启动定时调度器（APScheduler）
    from app.scheduler import init_scheduler

    init_scheduler()

    yield

    # 关闭调度器
    from app.scheduler import shutdown_scheduler

    shutdown_scheduler()
    logger.info("=== AI+政策助手 关闭 ===")


app = FastAPI(
    title="AI+政策助手",
    description="面向企业和个人的 AI 政策匹配系统（模块03 画像 + 模块04 匹配引擎）",
    version="2.1.0",
    lifespan=lifespan,
)

# 注册路由
app.include_router(api_router)

# 挂载前端静态资源（Track D：app/static/，零构建）
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def root():
    """根路径：渲染前端单页应用"""
    index_path = STATIC_DIR / "index.html"
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/info")
async def info():
    """后端运行信息（原根路径 JSON，迁至此处以释放 `/` 给前端）"""
    return {
        "name": "AI+政策助手",
        "version": "2.1.0",
        "docs": "/docs",
        "backends": {
            "llm": settings.LLM_BACKEND,
            "embedding": settings.EMBEDDING_BACKEND,
            "vector_store": settings.VECTOR_STORE_BACKEND,
            "enterprise_data": settings.ENTERPRISE_DATA_BACKEND,
            "crawler": settings.CRAWLER_BACKEND,
        },
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {"status": "ok"}
