"""鉴权 API（注册/登录/刷新/登出/当前用户）"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.memory import get_chat_history_store
from app.api.deps import _bearer, get_current_user, get_db
from app.core.exceptions import (
    InvalidCredentialsError,
    TokenError,
    UserExistsError,
)
from app.core.security import decode_token
from app.models.user import User
from app.schemas.auth import (
    ImportAnonymousRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.schemas.user import UserResponse
from app.services.auth_service import AuthService
from app.services.matcher.match_pipeline import MatchPipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["鉴权"])


def _svc(db: AsyncSession) -> AuthService:
    return AuthService(db)


@router.post("/register", response_model=TokenResponse)
async def register(
    req: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """注册（手机号或邮箱 + 密码），成功返回 access/refresh token"""
    try:
        user, access, refresh = await _svc(db).register(req)
    except UserExistsError as e:
        raise HTTPException(status_code=409, detail=e.message)
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    req: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """登录，成功返回 access/refresh token"""
    try:
        user, access, refresh = await _svc(db).login(req.account, req.password)
    except InvalidCredentialsError as e:
        raise HTTPException(status_code=401, detail=e.message)
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    req: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """用 refresh token 换新的 access/refresh（rotate）"""
    if not req.refresh_token:
        raise HTTPException(status_code=422, detail="refresh_token 不能为空")
    try:
        user, access, new_refresh = await _svc(db).refresh(req.refresh_token)
    except TokenError as e:
        raise HTTPException(status_code=401, detail=e.message)
    return TokenResponse(
        access_token=access,
        refresh_token=new_refresh,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout")
async def logout(
    _current: User = Depends(get_current_user),  # 强制登录态
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    body: Optional[RefreshRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    """登出：撤销当前 access（加黑名单）+ 撤销 refresh

    依赖 get_current_user 保证 access 有效且未在黑名单；creds 已被校验，
    此处再 decode 取 jti/exp 用于黑名单（同请求内 token 不变，decode 必成功）。
    """
    payload = decode_token(creds.credentials)
    await _svc(db).logout(
        access_jti=payload.get("jti"),
        access_exp=payload.get("exp"),
        refresh_token=body.refresh_token if body else None,
    )
    return {"detail": "已登出"}


@router.get("/me", response_model=UserResponse)
async def me(current: User = Depends(get_current_user)):
    """获取当前登录用户信息"""
    return UserResponse.model_validate(current)


@router.post("/import-anonymous")
async def import_anonymous(
    req: ImportAnonymousRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """登录后导入匿名期间的匹配结果 + 对话消息，归档到当前用户名下。

    - match：调 persist_results 落 match_results（删旧插新；新用户通常无旧数据）。
    - messages：逐条写入当前用户的对话历史（session_id=user_id）。
    """
    imported_match = 0
    if req.match and req.match.items:
        pipeline = MatchPipeline(db=db)
        imported_match = await pipeline.persist_results(
            db=db,
            user_id=current_user.id,
            user_type=req.match.user_type,
            entity_id=None,
            items=req.match.items,
        )

    imported_msgs = 0
    if req.messages:
        history = get_chat_history_store()
        try:
            for m in req.messages:
                await history.add_message(current_user.id, m.role, m.content)
            imported_msgs = len(req.messages)
        except Exception as e:
            logger.warning("导入匿名对话历史失败: %s", e)

    return {
        "imported_match_results": imported_match,
        "imported_messages": imported_msgs,
    }
