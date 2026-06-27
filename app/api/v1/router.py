"""API v1 路由汇总"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    auth,
    chat,
    crawler,
    enterprises,
    individuals,
    matches,
    parser,
    policies,
    profile,
    users,
)

api_router = APIRouter(prefix="/api/v1")

# 注册各子路由
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(enterprises.router)
api_router.include_router(individuals.router)
api_router.include_router(policies.router)
api_router.include_router(matches.router)
api_router.include_router(profile.router)
api_router.include_router(crawler.router)
api_router.include_router(parser.router)
api_router.include_router(chat.router)
